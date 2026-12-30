"""Trade_Detailed_Window item rows and whole-dollar cash entry."""

import polars as pl
from sp2.budget_panel import compact_amount
from sp2.trade_values import priced_regions
from src.shared.ui_sdk import LayoutSlots, RowLayout, RowSlot, Snapshot, Widgets

TRADE_ROW = RowLayout(
    "lstTradeSmallItem", 276, 16,
    (RowSlot("txtPrice", 219, 0, 57, 16), RowSlot("txtText", 0, 0, 220, 16)),
)
# The command stores amounts in Float64. The SDK editor uses zero decimal places.
MAX_CASH = 2**53 - 1
CASH_STEP = 1_000_000


class TradeRegions:
    """Cache the active party's holdings until the snapshot or party changes."""

    def __init__(self) -> None:
        self._source: pl.DataFrame | None = None
        self._owner: int | None = None
        self.prices: dict[int, float | None] = {}

    def refresh(self, state: Snapshot, owner: int | None) -> None:
        source = state.tables.get("sp2_territories")
        if source is self._source and owner == self._owner:
            return
        self._source, self._owner = source, owner
        self.prices = {}
        if source is not None:
            holdings = source if owner is None else source.filter(pl.col("country_id") == owner)
            prices = priced_regions(holdings).sort("id")
            self.prices = dict(prices.select("id", "price").iter_rows())

    @staticmethod
    def label(state: Snapshot, region: int) -> str:
        name = state.globals.get("sp2_region_labels", {}).get(str(region))
        return f"{name} (#{region})" if name else f"Region #{region}"


def cash_value(text: str) -> int | None:
    if not text:
        return 0
    if len(text) > 16 or not text.isascii() or not text.isdecimal():
        return None
    amount = int(text)
    return amount if amount <= MAX_CASH else None


def cash_label(value: float) -> str:
    return f"${value:,.2f}".removesuffix(".00")


def item_rows(
    ui: Widgets, anchor: str, key: str, assets: list[tuple[str, float | None]], selected: int | None = None,
) -> int | None:
    keys = tuple(f"{key}.asset.{i}" for i in range(len(assets)))

    def draw(index: int, row: LayoutSlots) -> None:
        nonlocal selected
        name, amount = assets[index]
        price = cash_label(amount) if amount is not None else "N/A"
        detail = f"{name} / {price}"
        if selected is not None:
            label_hit = row.hitbox("txtText", keys[index], tooltip=detail)
            price_hit = row.hitbox("txtPrice", keys[index] + ".price", tooltip=price)
            if label_hit or price_hit:
                selected = index
        row.text_at(
            "txtText", name, font_size=10 if len(name) > 30 else 12,
            color=(0.4, 0.9, 1.0, 1.0) if selected == index else None,
            test_id=keys[index] + ".name", tooltip=detail,
        )
        row.text_at(
            "txtPrice", price if amount is None or len(price) <= 9 else compact_amount(amount),
            font_size=10, test_id=keys[index] + ".amount", tooltip=price,
        )

    ui.row_list(anchor, TRADE_ROW, keys, draw)
    return selected
