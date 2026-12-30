"""Visible deployed groups and SDK earth context actions 101126–101128."""

from collections.abc import Callable

import polars as pl
from sp2.country_labels import country_label
from sp2.movement_denial import MovementDenials
from sp2.systems.battle_orders import active_battle
from sp2.systems.group_readiness import status_plan
from sp2.systems.land_attack import controller
from sp2.systems.land_routes import access_costs
from sp2.systems.naval_routes import naval_rosters, nearest_water
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
)
from sp2.systems.sp2_military import (
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    SP2MilitaryAction,
)
from src.shared.ui_sdk import Frame, Snapshot

_GROUP_COLUMNS = {
    "group_id",
    "owner_id",
    "region_id",
    "longitude",
    "latitude",
    "status",
}
_UNIT_COLUMNS = {"group_id", "owner_id", "qty"}
_READINESS = {
    STATUS_PARKED: "parked",
    STATUS_FORTIFIED: "fortified",
    STATUS_READY: "ready",
    STATUS_MOVING: "moving",
    STATUS_ATTACKING: "attacking",
}
_BRANCHES = {
    "infantry_count": UNIT_CATEGORY_INFANTRY,
    "ground_count": UNIT_CATEGORY_GROUND,
    "naval_count": UNIT_CATEGORY_NAVAL,
    "air_count": UNIT_CATEGORY_AIR,
}
_SCHEMA = {
    "id": pl.String,
    "owner": pl.String,
    "current_region_id": pl.Int64,
    "longitude": pl.Float64,
    "latitude": pl.Float64,
    "strength": pl.Int64,
    **dict.fromkeys(_BRANCHES, pl.Int64),
    "unit_type": pl.String,
    "readiness_status": pl.String,
}


def drag_owner(state: Snapshot) -> str | None:
    player = state.globals.get("sp2_player_country_id")
    return str(player) if type(player) is int and player > 0 else None


def _marker_rosters(state: Snapshot, units: pl.DataFrame) -> pl.DataFrame:
    designs = state.tables.get("sp2_unit_designs")
    types = state.tables.get("sp2_unit_type_defs")
    if (
        "design_id" in units and designs is not None and types is not None
        and {"design_id", "unit_type_id"} <= set(designs.columns)
        and {"id", "category"} <= set(types.columns)
    ):
        # Ambiguous links must never multiply a stack or erase an otherwise visible group.
        categories = (
            designs.select("design_id", "unit_type_id").filter(pl.col("design_id").is_unique())
            .join(types.select("id", "category").filter(pl.col("id").is_unique()),
                  left_on="unit_type_id", right_on="id")
            .select("design_id", "category")
        )
        roster = units.select("group_id", "owner_id", "qty", "design_id").join(categories, on="design_id", how="left")
    else:
        roster = units.with_columns(pl.lit(None, dtype=pl.Int64).alias("category"))
    qty = pl.col("qty").cast(pl.Int64).clip(lower_bound=0)
    totals = roster.group_by("group_id").agg(
        pl.col("owner_id").n_unique().alias("owners"),
        pl.col("owner_id").first(),
        qty.sum().alias("strength"),
        *(qty.filter(pl.col("category") == category).sum().alias(name) for name, category in _BRANCHES.items()),
    ).filter((pl.col("owners") == 1) & (pl.col("strength") > 0))
    complete = pl.sum_horizontal(*_BRANCHES) == pl.col("strength")
    return totals.with_columns(pl.when(complete).then(pl.col(name)).alias(name) for name in _BRANCHES)


def deployed_groups(state: Snapshot, inspected: int | None = None) -> pl.DataFrame:
    player = state.globals.get("sp2_player_country_id")
    groups = state.tables.get("sp2_unit_groups")
    units = state.tables.get("sp2_units")
    if (
        type(player) is not int
        or groups is None
        or units is None
        or not _GROUP_COLUMNS.issubset(groups.columns)
        or not _UNIT_COLUMNS.issubset(units.columns)
    ):
        return pl.DataFrame(schema=_SCHEMA)
    # SDK sp2_data_control_layer.cpp:199–212 shows non-neutral countries
    # plus the inspected country, independently of command authority.
    owners = set(
        access_costs(
            player, state.tables.get("sp2_treaties"), state.tables.get("sp2_wars")
        )
    )
    if type(inspected) is int and inspected > 0:
        owners.add(inspected)
    deployed = groups.filter(
        pl.col("owner_id").is_in(sorted(owners))
        & (pl.col("region_id") >= 0)
        & (pl.col("group_id") > 0)
        & pl.col("group_id").is_unique()
        & pl.col("status").is_in(list(_READINESS))
        & pl.col("longitude").is_between(-180, 180)
        & pl.col("latitude").is_between(-90, 90)
    )
    if "deploy_due_day" in deployed:
        deployed = deployed.filter(pl.col("deploy_due_day").fill_null(0) == 0)
    at_sea = deployed.filter(pl.col("region_id") == 0)
    if at_sea.height:
        fleets = naval_rosters(state.tables, at_sea["group_id"].to_list())
        allowed = [gid for gid, owner in at_sea.select("group_id", "owner_id").iter_rows() if (gid, owner) in fleets]
        deployed = deployed.filter((pl.col("region_id") > 0) | pl.col("group_id").is_in(allowed))
    # A permanent reserve group also has a saved location. A marker requires
    # a deployed group and at least one surviving unit with the same owner.
    quantities = _marker_rosters(state, units.filter(pl.col("group_id").is_in(deployed["group_id"].implode())))
    return (
        deployed.join(quantities, on=["group_id", "owner_id"], how="inner")
        .sort("group_id")
        .select(
            pl.col("group_id").cast(pl.String).alias("id"),
            pl.col("owner_id").cast(pl.String).alias("owner"),
            pl.col("region_id").cast(pl.Int64).alias("current_region_id"),
            pl.col("longitude").cast(pl.Float64),
            pl.col("latitude").cast(pl.Float64),
            "strength",
            *_BRANCHES,
            pl.lit("group").alias("unit_type"),
            pl.col("status").replace_strict(_READINESS).alias("readiness_status"),
        )
    )


class AttackConfirmation:
    """Keep the original orders bound to the controller shown in the dialog."""

    def __init__(self) -> None:
        self.orders: tuple[SP2MilitaryAction, ...] = ()
        self.denials = MovementDenials()

    def render(self, state: Snapshot, frame: Frame) -> None:
        self.denials.render(state, frame)
        if not self.orders:
            return
        first = self.orders[0]
        if (
            first.player_id != frame.net_client.player_id
            or first.player_id != state.globals.get("sp2_player_id")
            or first.actor_country_id != state.globals.get("sp2_player_country_id")
        ):
            self.orders = ()
            return
        country = first.attack_country_id
        template = "Unit_Attack_Confirm_Window"
        ui = frame.ui
        with ui.window(
            "Confirm attack",
            x=int((ui.viewport_width() - 225) / 2),
            y=int((ui.viewport_height() - 144) / 2),
            w=225,
            h=144,
            closable=False,
            frameless=True,
            layout_template=template,
            test_id="unit.attack.confirm",
        ) as opened:
            if not opened:
                return
            slots = ui.slots(template)
            slots.text("txtTransparentLabel1", "Confirm military order")
            slots.text("txtTransparentLabel2", "Enter the territory of")
            slots.text(
                "txtCountry",
                country_label(state, country),
                test_id="unit.attack.country",
            )
            slots.text("txtTransparentLabel3", "This will declare war.")
            if slots.button("btnYes", "YES", "unit.attack.yes"):
                orders, self.orders = self.orders, ()
                self.denials.send(state, frame, orders)
            if slots.button("btnNo", "NO", "unit.attack.no"):
                self.orders = ()


def _change_status(state: Snapshot, frame: Frame, player: int, selected: pl.DataFrame) -> None:
    # SDK sp2_background_earth.cpp:327–359,3833–3840,8389 and
    # sp2_data_control_layer.cpp:680–706 issue one request per group.
    groups = sorted(int(gid) for gid in selected["id"])
    options = {}
    labels = []
    for tag, label in (("park_group", "Park"), ("ready_group", "Ready"), ("fortify_group", "Fortify")):
        eligible = [
            gid for gid in groups if not isinstance(status_plan(state.tables, player, gid, tag), str)
        ]
        if eligible:
            key = "map.status." + tag
            options[key] = (tag, eligible)
            labels.append((key, label))
    if not labels:
        return
    choice = frame.ui.submenu("Change status", tuple(labels), test_id="map.status")
    if choice in options:
        tag, eligible = options[choice]
        for gid in eligible:
            frame.net_client.send_action(SP2MilitaryAction(
                player_id=frame.net_client.player_id,
                action_type=tag,
                actor_country_id=player,
                group_id=gid,
            ))


def activate_group(state: Snapshot, frame: Frame, view_units: Callable[[int], None]) -> None:
    # SDK sp2_background_earth.cpp:4201–4224. Selection can go stale
    # between pointer release and the next authoritative snapshot.
    marker = frame.activated_unit_id
    player = state.globals.get("sp2_player_country_id")
    if (
        not isinstance(marker, str)
        or frame.selected_unit_ids != frozenset((marker,))
        or frame.selected_unit_id != marker
        or type(player) is not int
        or frame.net_client.player_id != state.globals.get("sp2_player_id")
        or not frame.has_panel("UNIT_LIST")
    ):
        return
    if deployed_groups(state).filter(
        (pl.col("id") == marker) & (pl.col("owner") == str(player))
    ).height == 1:
        view_units(int(marker))
        frame.select_target(str(player), True)
        frame.open_panel("UNIT_LIST")


def move_selected(
    state: Snapshot,
    frame: Frame,
    inspected: int | None = None,
    confirmation: AttackConfirmation | None = None,
    view_units: Callable[[int], None] | None = None,
    split_menu: Callable[[Snapshot, Frame, int, int], None] | None = None,
) -> None:
    # SDK sp2_background_earth.cpp:3851-3895, 8192-8199. The inspected
    # country is independent of the principal controlling the selected group.
    selected = frame.selected_unit_id
    drop = frame.unit_drop
    target = drop.region_id if drop else frame.selected_region_id
    player = state.globals.get("sp2_player_country_id")
    if (
        not isinstance(selected, str)
        or not selected.isdecimal()
        or type(player) is not int
        or frame.net_client.player_id != state.globals.get("sp2_player_id")
    ):
        return
    selection = frame.selected_unit_ids or frozenset((selected,))
    if selected not in selection:
        return
    if drop and (drop.unit_ids != selection or confirmation is None):
        return
    if confirmation and confirmation.orders:
        return
    visible = deployed_groups(state, inspected)
    markers = visible.filter(
        pl.col("id").is_in(list(selection)) & (pl.col("owner") == str(player))
    )
    if markers.height != len(selection):
        return
    engaged = [
        gid for gid, region in markers.select("id", "current_region_id").iter_rows()
        if active_battle(state.tables, player, region, int(gid))
    ]
    movable = markers.filter(
        (pl.col("readiness_status") != "attacking") & ~pl.col("id").is_in(engaged)
    )

    costs = access_costs(
        player, state.tables.get("sp2_treaties"), state.tables.get("sp2_wars")
    )

    def dispatch(
        sources: pl.DataFrame,
        *,
        region: int = 0,
        merge: int = 0,
        naval_node: int | None = None,
        enemy: int = 0,
        attack: int = 0,
    ) -> None:
        # SDK sp2_background_earth.cpp:8192–8199 collects the selected IDs.
        # Keep each route independently authorized and acknowledged.
        orders = tuple(
            SP2MilitaryAction(
                player_id=frame.net_client.player_id,
                action_type="move_unit_group",
                actor_country_id=player,
                group_id=int(group),
                target_region_id=region,
                naval_node=naval_node,
                merge_with_group_id=merge,
                attack_country_id=enemy,
                attack_group_id=attack,
            )
            for group in sources["id"]
        )
        # SDK sp2_data_control_layer.cpp:639–654 only prompts for an
        # implicit attack, when Move would start a war with a neutral.
        if enemy and not attack and confirmation is not None:
            confirmation.orders = orders
            return
        if confirmation is not None:
            confirmation.denials.send(state, frame, orders)
            return
        for order in orders:
            frame.net_client.send_action(order)

    # SDK sp2_background_earth.cpp:8159–8185 excludes the clicked group
    # even when it belongs to the current selection.
    # SDK sp2_background_earth.cpp:4770–4783 drops use the default move,
    # even if a foreign marker happens to cover the destination.
    clicked = None if drop else frame.context_unit_id
    if clicked in selection and movable.height:
        _change_status(state, frame, player, movable)
    if clicked in selection and frame.clear_unit_selection and frame.ui.menu_item(
        "Deselect", test_id="map.deselect"
    ):
        # SDK sp2_background_earth.cpp:8337–8346 clears the entire set.
        frame.clear_unit_selection()
        if frame.panel_visible("UNIT_LIST"):
            frame.toggle_panel("UNIT_LIST")
        return
    if clicked in selection and split_menu and len(selection) == 1 and movable.height:
        split_menu(state, frame, player, int(selected))
    if clicked in selection and view_units and frame.ui.menu_item(
        "View units list", test_id="map.view_units"
    ):
        # SDK sp2_background_earth.cpp:8355–8367 takes the first ID of
        # the ordered set, even when another selected marker was clicked.
        view_units(min(int(group) for group in selection))
        frame.select_target(str(player), True)
        frame.open_panel("UNIT_LIST")
        return
    if clicked:
        receivers = visible.filter(
            (pl.col("id") == clicked) & (pl.col("owner") == str(player))
            & pl.col("readiness_status").is_in(["parked", "ready", "fortified"])
        )
        if receivers.height and not active_battle(
            state.tables, player, receivers["current_region_id"].item(), int(clicked)
        ):
            at_sea = receivers["current_region_id"].item() == 0
            sources = movable.filter(
                (pl.col("id") != clicked) & ((pl.col("current_region_id") == 0) == at_sea)
            )
            if sources.height and frame.ui.menu_item("Merge", test_id="map.merge_selected"):
                dispatch(sources, merge=int(clicked))
                return

    # A mixed selection must never send a fleet inland or embark land units.
    geo = drop.geo if drop else frame.context_geo
    if clicked:
        foreign_fleet = visible.filter(
            (pl.col("id") == clicked) & (pl.col("owner") != str(player))
            & (pl.col("current_region_id") == 0)
        )
        sources = movable.filter(pl.col("current_region_id") == 0)
        if foreign_fleet.height and sources.height:
            country = int(foreign_fleet["owner"].item())
            if costs.get(country) != 2 and frame.ui.menu_item("Attack", test_id="map.attack_selected"):
                dispatch(sources, enemy=country, attack=int(clicked))
                return
    if clicked not in selection and target in (None, 0) and geo is not None:
        fleets = movable.filter(pl.col("current_region_id") == 0)
        if fleets.height and (drop or frame.ui.menu_item("Move", test_id="map.move_selected")):
            node = nearest_water(state.tables, geo)
            if node is not None:
                dispatch(fleets, naval_node=node)
            elif frame.show_message:
                frame.show_message("Move", "No water destination available")
        return
    movable = movable.filter(pl.col("current_region_id") > 0)
    if clicked and movable.height:
        foreign = visible.filter(
            (pl.col("id") == clicked) & (pl.col("owner") != str(player))
        )
        if foreign.height:
            country = int(foreign["owner"].item())
            region = foreign["current_region_id"].item()
            if (
                controller(state.tables, region) == country
                and costs.get(country) != 2
                and frame.ui.menu_item("Attack", test_id="map.attack_selected")
            ):
                dispatch(movable, region=region, enemy=country, attack=int(clicked))
                return
    if clicked not in selection and type(target) is int and target > 0:
        sources = movable.filter(pl.col("current_region_id") != target)
        if sources.height and (drop or frame.ui.menu_item("Move", test_id="map.move_selected")):
            owner = controller(state.tables, target)
            enemy = (
                owner
                if owner and owner not in costs and confirmation is not None
                else 0
            )
            dispatch(sources, region=target, enemy=enemy)
