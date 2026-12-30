"""SDK 1.5.7 EMilitaryStatus values for authoritative group state."""

STATUS_PARKED = 0
STATUS_READY = 1
STATUS_FORTIFIED = 2
STATUS_MOVING = 3
STATUS_DEPLOYING = 4
STATUS_ATTACKING = 5
STATUS_TRAINING = 6
STATUS_UPGRADING = 7
STATUS_FOR_SALE = 8
STATUS_IN_TRANSIT = 9
STATUS_READY_TO_DEPLOY = 10

GVT_MILITARY_DICTATORSHIP = 5

# The transport tags keep Park (status zero) distinct from an omitted target.
READINESS_ORDERS = {
    "park_group": STATUS_PARKED,
    "ready_group": STATUS_READY,
    "fortify_group": STATUS_FORTIFIED,
}
PARK_DAYS = 2.0
FORTIFY_DAYS = 2.0


def clear_readiness(group: dict) -> None:
    if "readiness_target" in group:
        group["readiness_target"] = None
        group["readiness_days"] = None


def advance_readiness(group: dict, elapsed: float) -> None:
    # SDK sp2_unit_mover.cpp:1127–1155. A parked group must reach Ready
    # before it can fortify. Carry any unused time into the second stage.
    remaining = group["readiness_days"] - elapsed
    target = group["readiness_target"]
    if remaining <= 1e-9:
        group["status"] = target
        clear_readiness(group)
    else:
        if target == STATUS_FORTIFIED and remaining <= FORTIFY_DAYS + 1e-9:
            group["status"] = STATUS_READY
        group["readiness_days"] = remaining


def remaining_mobilization(group: dict) -> float | None:
    if group["status"] != STATUS_PARKED:
        return None
    if preparing_move(group):
        return group["move_days_remaining"]
    target = group.get("readiness_target")
    if target is None:
        return None
    return group["readiness_days"] - (FORTIFY_DAYS if target == STATUS_FORTIFIED else 0.0)


def preparing_move(group: dict) -> bool:
    return group.get("status") == STATUS_PARKED and bool(group.get("path_node_ids"))


def readiness_days(government: int) -> float:
    # SDK sp2_unit_mover.cpp:49,1518–1524 and sp2_constants.h:978.
    return 4.0 * (0.5 if government == GVT_MILITARY_DICTATORSHIP else 1.0)

COMBAT_STATUSES = frozenset(
    {
        STATUS_PARKED,
        STATUS_READY,
        STATUS_FORTIFIED,
        STATUS_MOVING,
        STATUS_ATTACKING,
    }
)


def can_participate(group: dict) -> bool:
    return group.get("status") in COMBAT_STATUSES and not group.get("deploy_due_day")
