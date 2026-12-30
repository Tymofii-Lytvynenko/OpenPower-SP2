"""Render the installed lstUnitDeployItem slots from the authoritative roster."""

from math import ceil

from sp2.unit_list import Unit
from src.shared.ui_sdk import (
    Frame,
    LayoutSlots,
    RowLayout,
    RowSlot,
    Snapshot,
    SurfaceDrop,
)

DEPLOY_ROW = RowLayout(
    "lstUnitDeployItem", 437, 18,
    (
        RowSlot("picType", 1, 1, 22, 16),
        RowSlot("txtName", 23, 1, 251, 16),
        RowSlot("picTraining", 23, 3, 7, 11),
        RowSlot("frmProgress", 274, 1, 162, 16),
        RowSlot("frmProgress/btnUnfilled", 277, 4, 81, 10),
        RowSlot("frmProgress/lblValue", 359, 3, 77, 12),
        RowSlot("frmProgress/btnFill", 277, 5, 80, 8),
    ),
)


def draw_reserves(
    state: Snapshot, frame: Frame, path: str, rows: list[Unit], selected: tuple[int, ...], category: str,
) -> tuple[int | None, set[int], tuple[int, SurfaceDrop] | None]:
    # SDK sp2_unit_ground_deployment_window.cpp:204–249,610–622.
    # A queued ID stays unavailable until the server removes its course.
    queue = state.tables.get("sp2_training_queue")
    training = set() if queue is None or queue.is_empty() else set(queue["unit_id"])
    progress: dict[int, tuple[float, str]] = {}
    if training and queue is not None and {"start_day", "completion_day"} <= set(queue.columns):
        day = state.time.total_minutes / 1440.0
        for uid, start, end in queue.select("unit_id", "start_day", "completion_day").iter_rows():
            if start is not None and end is not None and start < end:
                fraction = min(1.0, max(0.0, (day - start) / (end - start)))
                progress[uid] = (fraction, f"{max(0, ceil(end - day))} days")
    keys = tuple(f"unit_reserves.row.{row['unit_id']}" for row in rows)
    clicked = None
    dropped = None

    def draw(index: int, ui: LayoutSlots) -> None:
        nonlocal clicked, dropped
        row = rows[index]
        uid = row["unit_id"]
        title = f"{row['qty']:,} {row['name']}"
        if ui.button_at(
            "picType", f"##reserve{uid}", keys[index], offset=(-1, -1),
            size=(DEPLOY_ROW.width, DEPLOY_ROW.height), tooltip=title,
        ):
            clicked = index
        # Query immediately after the row button. Labels and progress bars
        # below would replace the last active item in the input backend.
        if frame.item_drop and (target := frame.item_drop()) is not None:
            dropped = uid, target
        color = (0.50, 0.91, 1.0, 1.0) if uid in selected else None
        ui.text_at("picType", category[:2], font_size=11, color=color)
        ui.text_at("picTraining", str(row["training"]), font_size=11)
        ui.text_at("txtName", title, offset=(11, 0), max_width=238, color=color, font_size=13)
        if uid in training:
            ratio, label = progress.get(uid, (0.0, "Training"))
            ui.meter("frmProgress/btnUnfilled", ratio, (0.85, 0.69, 0.16, 1.0))
            ui.text_at("frmProgress/lblValue", label, font_size=11, test_id=keys[index] + ".days")

    frame.ui.row_list("Unit_Ground_Deployment_Window/" + path, DEPLOY_ROW, keys, draw)
    return clicked, training, dropped
