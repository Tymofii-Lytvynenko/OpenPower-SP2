"""Production headless SP2 session host with fail-closed player/AI authority (P1).

Simulation and persistence are supplied by the application composition root.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import copy
from pathlib import Path

import polars as pl
from sp2.authority import authorized
from sp2.calendar_dates import display_date
from sp2.country_labels import country_label
from sp2.diplomatic_pilot import diplomatic_profile, enable_diplomatic
from sp2.migrations import migrate_sp2_checkpoint
from sp2.pilot import enable, fiscal_profile
from sp2.registration import contribute
from sp2.simulation import advance
from sp2.systems.battle_orders import reconcile_fleet_contacts
from sp2.systems.unit_ids import remember_unit_ids
from src.shared.actions import GameAction
from src.shared.headless import HeadlessRuntime, HeadlessServices
from src.shared.state import GameState


def _validate_player_country(state: GameState, player_country_id: int) -> None:
    if type(player_country_id) is not int or player_country_id < 1:
        raise ValueError(f"Invalid player_country_id: {player_country_id!r}")
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty() or "id" not in countries.columns:
        raise ValueError("Cannot select player country: sp2_countries is missing or empty.")
    matched = countries.filter(pl.col("id").cast(pl.Int64) == player_country_id)
    if matched.height != 1:
        raise ValueError(f"Player country {player_country_id} not found in sp2_countries.")
    if "activated" in matched.columns and not bool(matched["activated"][0]):
        raise ValueError(f"Player country {player_country_id} is not activated.")


class SP2HeadlessSession:
    """Authoritative headless SP2 game session with fail-closed authority boundaries."""

    def __init__(
        self,
        engine: HeadlessRuntime,
        services: HeadlessServices,
        state: GameState,
        *,
        player_country_id: int,
        player_id: str = "player",
    ) -> None:
        if not isinstance(player_id, str) or not player_id.strip():
            raise ValueError("player_id must be a non-empty string.")
        _validate_player_country(state, player_country_id)
        remember_unit_ids(state)

        self.engine = engine
        self._save = services.save
        self.state = state
        self.player_id = player_id
        self.player_country_id = player_country_id

        # Fail-closed authority boundary: never leave sp2_controller_countries unset.
        grants = state.globals.get("sp2_controller_countries")
        if not isinstance(grants, dict):
            grants = {}
            state.globals["sp2_controller_countries"] = grants
        grants[player_id] = player_country_id
        state.globals["sp2_player_id"] = player_id
        state.globals["sp2_player_country_id"] = player_country_id
        # Older saves made before the first tick have no committed day.
        # Pending HUD minutes belong to the next complete simulation interval.
        state.globals.setdefault("sp2_game_time_days", state.time.total_minutes / 1440.0)

    @classmethod
    def create(
        cls,
        state: GameState,
        *,
        player_country_id: int,
        player_id: str = "player",
        services: HeadlessServices,
        dev_mode: bool = False,
    ) -> SP2HeadlessSession:
        """Create a new headless SP2 session from an initialized GameState."""
        engine = services.create_runtime(contribute().systems, dev_mode)
        engine.snapshot_system_state(state)
        return cls(
            engine,
            services,
            state,
            player_country_id=player_country_id,
            player_id=player_id,
        )

    def enable_ai_for_non_player_countries(
        self,
        *,
        country_ids: Iterable[int] | None = None,
        enable_fiscal: bool = True,
        enable_diplomacy: bool = True,
        ehe_defaults: Mapping[str, float] | None = None,
        interval_days: int = 30,
    ) -> list[int]:
        """Opt-in AI controllers for activated non-player countries; never the player country."""
        countries = self.state.tables.get("sp2_countries")
        if countries is None or countries.is_empty():
            return []
        activated_ids = [
            int(cid)
            for cid, act in countries.select(
                "id",
                "activated" if "activated" in countries.columns else pl.lit(True).alias("activated"),
            ).iter_rows()
            if bool(act)
        ]
        if country_ids is None:
            targets = [cid for cid in sorted(activated_ids) if cid != self.player_country_id]
        else:
            requested = [int(cid) for cid in country_ids]
            if self.player_country_id in requested:
                raise PermissionError(
                    f"Cannot grant autonomous AI control over player country {self.player_country_id}."
                )
            active_set = set(activated_ids)
            targets = sorted(cid for cid in requested if cid in active_set)

        defaults = dict(ehe_defaults or {})
        grants = self.state.globals["sp2_controller_countries"]
        enabled: list[int] = []
        for cid in targets:
            if enable_fiscal:
                p_name = f"ai_fiscal_{cid}"
                grants[p_name] = cid
                enable(
                    self.state,
                    p_name,
                    cid,
                    fiscal_profile(cid, defaults),
                    interval_days=interval_days,
                )
            if enable_diplomacy:
                d_name = f"ai_dip_{cid}"
                grants[d_name] = cid
                enable_diplomatic(
                    self.state,
                    d_name,
                    cid,
                    diplomatic_profile(cid, defaults),
                    interval_days=interval_days,
                )
            enabled.append(cid)
        return enabled

    def validate_player_action(self, action: GameAction) -> None:
        """Both immediate and scheduled intents require the session principal."""
        if getattr(action, "player_id", None) != self.player_id:
            raise PermissionError("Player action must carry the session player_id.")
        actor = getattr(action, "actor_country_id", None)
        if actor is not None and actor != self.player_country_id:
            raise PermissionError(
                f"Player '{self.player_id}' cannot command country {actor} "
                f"(owned country: {self.player_country_id})."
            )

    def queue_player_action(self, action: GameAction) -> None:
        self.validate_player_action(action)
        self.state.current_actions.append(action)

    def advance_minutes(self, minutes: int) -> list[tuple[int, float]]:
        """Advance simulation deterministically via sp2.simulation.advance()."""
        return advance(self.engine, self.state, minutes)

    def advance_days(self, days: int) -> list[tuple[int, float]]:
        """Advance simulation by whole game days."""
        if type(days) is not int or days < 0:
            raise ValueError("Expected non-negative integer days.")
        return self.advance_minutes(days * 1440)

    def save(self, save_dir: Path | str, save_name: str, *, automatic: bool = False) -> Path:
        """Persist authoritative GameState and system checkpoints to an isolated directory."""
        target_dir = Path(save_dir).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        self.engine.snapshot_system_state(self.state)
        checkpoint = self.state
        if self.state.globals.get("sp2_mode") == "free_play":
            checkpoint = copy(self.state)
            checkpoint.globals = dict(self.state.globals)
            checkpoint.globals["checkpoint_display"] = {
                "country": country_label(self.state, self.player_country_id),
                "game_time": display_date(
                    self.state.time.total_minutes,
                    self.state.globals.get("sp2_pending_minutes"),
                ),
            }
            if automatic:
                checkpoint.globals["checkpoint_display"]["automatic"] = True
        ok = self._save(target_dir, save_name, checkpoint)
        if not ok:
            raise RuntimeError(f"Failed to save SP2 session '{save_name}' to '{target_dir}'.")
        return target_dir / "saves" / save_name

    @classmethod
    def load(
        cls,
        save_dir: Path | str,
        save_name: str,
        *,
        services: HeadlessServices,
        dev_mode: bool = False,
    ) -> SP2HeadlessSession:
        """Restore an SP2HeadlessSession deterministically from a saved checkpoint."""
        target_dir = Path(save_dir).resolve()
        state = services.load(target_dir, save_name)
        if state is None:
            raise FileNotFoundError(f"Save '{save_name}' not found under '{target_dir}'.")
        state.globals.pop("checkpoint_display", None)
        player_id = state.globals.get("sp2_player_id")
        player_cid = state.globals.get("sp2_player_country_id")
        if type(player_cid) is not int:
            raise ValueError("Restored save is missing integer sp2_player_country_id.")
        # Construction installs a new game's initial grant. A checkpoint must
        # already contain that grant before construction can overwrite it.
        if (
            not isinstance(player_id, str)
            or not isinstance(state.globals.get("sp2_controller_countries"), dict)
            or not authorized(state, player_id, player_cid)
        ):
            raise ValueError("Checkpoint is missing its player grant")
        migrate_sp2_checkpoint(state)
        reconcile_fleet_contacts(state)
        engine = services.create_runtime(contribute().systems, dev_mode)
        engine.restore_system_state(state)
        return cls(
            engine,
            services,
            state,
            player_country_id=player_cid,
            player_id=player_id,
        )
