"""Controlled pre-existing bilateral wars on the installed map for delivery and route regressions."""

import polars as pl
from sp2.systems.sp2_military import (
    _leave_shared_alliances,
    _sync_war_diplomatic_and_political_flags,
)


def existing_wars(state, target, attackers):
    """Start after hostilities began. A fresh declaration has a separate coalition test."""
    assert "sp2_wars" not in state.tables
    grants = state.globals["sp2_controller_countries"]
    rows = []
    for actor in attackers:
        principal, = [name for name, cid in grants.items() if cid == actor]
        assert _leave_shared_alliances(state, principal, actor, {target}) is None
        rows.append({
            "war_id": len(rows) + 1, "is_active": True, "declared_minute": state.time.total_minutes,
            "master_attacking": actor, "master_defending": target,
            "attacking_side": [actor], "defending_side": [target],
            "attacker_wants_peace": False, "defender_wants_peace": True,
        })
    state.update_table("sp2_wars", pl.DataFrame(rows))
    for actor in attackers:
        _sync_war_diplomatic_and_political_flags(state, declaration=(actor, [target]))
