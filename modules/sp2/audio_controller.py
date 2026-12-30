"""Session-local SP2 audio cue and adaptive music mood controller.

Talks strictly to the Core UI SDK AudioPort protocol so gameplay UI modules never
depend on arcade or sp2_importer directly.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import polars as pl
from sp2.systems.sp2_covert import (
    CELL_STATE_PREPARING_MISSION,
    CELL_STATE_READY_TO_EXECUTE,
)
from sp2.systems.sp2_diplomacy import active_war_pairs
from src.shared.ui_sdk import AudioPort, Frame, Snapshot

_MOVE_ACTION_NAMES = frozenset({"move_group", "deploy_group", "deploy_units"})
_MILITARY_ACTION_NAMES = frozenset(
    {
        "attack_group",
        "bombard_region",
        "start_production",
        "train_units",
        "mobilize_reserve",
        "retreat_group",
    }
)


def _int_stat(stats: Mapping[str, object], key: str) -> int:
    val: object = stats.get(key, 0)
    return int(val) if isinstance(val, int) and not isinstance(val, bool) else 0


def _select_war_mood(state: Snapshot, player: int, enemies: set[int]) -> str:
    countries = state.tables.get("sp2_countries")
    if (
        countries is None
        or not {"id", "military_rank"} <= set(countries.columns)
        or not enemies
    ):
        return "winning"
    p_rows = countries.filter(pl.col("id") == player)
    e_rows = countries.filter(pl.col("id").is_in(sorted(enemies)))
    if p_rows.height != 1 or e_rows.is_empty():
        return "winning"
    p_rank_raw: object = cast(object, p_rows["military_rank"].item())
    if not isinstance(p_rank_raw, int) or isinstance(p_rank_raw, bool):
        return "winning"
    e_ranks = [
        int(v)
        for v in cast(list[object], e_rows["military_rank"].to_list())
        if isinstance(v, int) and not isinstance(v, bool)
    ]
    if not e_ranks:
        return "winning"
    return "winning" if p_rank_raw <= min(e_ranks) else "loosing"


def resolve_adaptive_mood(state: Snapshot, player: int) -> str:
    """Choose SDK adaptive music mood: nuclear > wartime (winning/loosing) > sneaky > main."""
    nukes = state.tables.get("sp2_launched_nukes")
    if nukes is not None and not nukes.is_empty():
        return "nuclear"
    wars = active_war_pairs(state.tables.get("sp2_wars"))
    enemies = {b for a, b in wars if a == player}
    if enemies:
        return _select_war_mood(state, player, enemies)
    cells = state.tables.get("sp2_covert_cells")
    if (
        cells is not None
        and not cells.is_empty()
        and {"owner_id", "actual_status"} <= set(cells.columns)
    ):
        active_ops = cells.filter(
            (pl.col("owner_id") == player)
            & pl.col("actual_status").is_in(
                [CELL_STATE_PREPARING_MISSION, CELL_STATE_READY_TO_EXECUTE]
            )
        )
        if not active_ops.is_empty():
            return "sneaky"
    return "main"


def _command_sfx_key(entry: Mapping[str, object]) -> str:
    if entry.get("status") != "executed":
        return "invalid_action"
    action = str(entry.get("action") or entry.get("action_type") or "").lower()
    if "nuke" in action or "launch_nuke" in action:
        return "nuclear_launch"
    if action in _MOVE_ACTION_NAMES:
        return "military_move"
    if action in _MILITARY_ACTION_NAMES:
        return "military_order"
    return "confirm_order"


class SP2AudioController:
    """Translate authoritative SP2 snapshot transitions into Core AudioPort calls."""

    def __init__(self) -> None:
        self._manifest_dir: Path | None = None
        self._sfx: dict[str, Path] = {}
        self._moods: dict[str, tuple[Path, ...]] = {}
        self._active_mood: str = ""
        self._seen_commands: set[str] = set()
        self._initialized: bool = False
        self._last_nuke_launched: int = 0
        self._last_nuke_impacted: int = 0
        self._last_nuke_intercepted: int = 0
        self._last_political_seq: int = 0
        self._last_launched_nuke_ids: set[int] = set()

    def _load_manifest_entries(
        self, audio_dir: Path, raw: Mapping[object, object]
    ) -> None:
        sfx_raw: object = raw.get("sfx")
        if isinstance(sfx_raw, Mapping):
            for key, rel in sfx_raw.items():
                if isinstance(key, str) and isinstance(rel, str):
                    self._sfx[key] = (audio_dir / rel).resolve()
        moods_raw: object = raw.get("moods")
        if isinstance(moods_raw, Mapping):
            for mood, items in moods_raw.items():
                if isinstance(mood, str) and isinstance(items, list):
                    paths = tuple(Path(p) for p in items if isinstance(p, str))
                    if paths:
                        self._moods[mood] = paths

    def _ensure_manifest(self, audio_dir: Path | None) -> bool:
        if not isinstance(audio_dir, Path):
            return False
        if self._manifest_dir == audio_dir:
            return bool(self._sfx or self._moods)
        self._manifest_dir = audio_dir
        self._sfx.clear()
        self._moods.clear()
        manifest_file = audio_dir / "manifest.json"
        if not manifest_file.is_file():
            return False
        try:
            raw: object = cast(
                object, json.loads(manifest_file.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError):
            return False
        if isinstance(raw, Mapping):
            self._load_manifest_entries(audio_dir, raw)
        return bool(self._sfx or self._moods)

    def play_event(self, audio: AudioPort, event_key: str) -> bool:
        path = self._sfx.get(event_key)
        if path is None:
            return False
        return audio.play_sfx(path)

    def _baseline(self, state: Snapshot) -> None:
        self._seen_commands = {
            str(entry.get("command_id") or "")
            for entry in state.journal.command_results
            if entry.get("command_id")
        }
        stats_raw = state.globals.get("sp2_nuclear_stats")
        if isinstance(stats_raw, Mapping):
            stats = cast(Mapping[str, object], stats_raw)
            self._last_nuke_launched = _int_stat(stats, "missiles_launched")
            self._last_nuke_impacted = _int_stat(stats, "missiles_impacted")
            self._last_nuke_intercepted = _int_stat(stats, "missiles_intercepted")
        pol = state.globals.get("sp2_political_events")
        if isinstance(pol, list) and pol:
            last = pol[-1]
            if isinstance(last, Mapping):
                seq: object = last.get("sequence", 0)
                if isinstance(seq, int) and not isinstance(seq, bool):
                    self._last_political_seq = seq
        nukes = state.tables.get("sp2_launched_nukes")
        if nukes is not None and "missile_id" in nukes.columns:
            self._last_launched_nuke_ids = {
                int(v)
                for v in cast(list[object], nukes["missile_id"].to_list())
                if isinstance(v, int) and not isinstance(v, bool)
            }
        self._initialized = True

    def _detect_incoming_nuke_alert(self, state: Snapshot, player: int) -> bool:
        nukes = state.tables.get("sp2_launched_nukes")
        if (
            nukes is None
            or nukes.is_empty()
            or not {"missile_id", "target_country_id"} <= set(nukes.columns)
        ):
            return False
        current_ids: set[int] = set()
        incoming_alert = False
        for mid, target in cast(
            list[tuple[object, object]],
            nukes.select("missile_id", "target_country_id").iter_rows(),
        ):
            if isinstance(mid, int) and not isinstance(mid, bool):
                current_ids.add(mid)
                if mid not in self._last_launched_nuke_ids and target == player:
                    incoming_alert = True
        self._last_launched_nuke_ids = current_ids
        return incoming_alert

    def _emit_nuclear_sfx(
        self, state: Snapshot, audio: AudioPort, player: int
    ) -> str | None:
        if self._detect_incoming_nuke_alert(state, player):
            self.play_event(audio, "nuclear_warning")
            return "nuclear_warning"

        stats_raw = state.globals.get("sp2_nuclear_stats")
        if not isinstance(stats_raw, Mapping):
            return None
        stats = cast(Mapping[str, object], stats_raw)
        impacted = _int_stat(stats, "missiles_impacted")
        intercepted = _int_stat(stats, "missiles_intercepted")
        launched = _int_stat(stats, "missiles_launched")
        cue: str | None = None
        if impacted > self._last_nuke_impacted:
            cue = "nuclear_strike"
        elif intercepted > self._last_nuke_intercepted:
            cue = "amds_success"
        elif launched > self._last_nuke_launched:
            cue = "nuclear_launch"
        self._last_nuke_impacted = impacted
        self._last_nuke_intercepted = intercepted
        self._last_nuke_launched = launched
        if cue is not None:
            self.play_event(audio, cue)
        return cue

    def _emit_political_news_sfx(
        self, state: Snapshot, audio: AudioPort, player: int, *, suppressed: bool
    ) -> None:
        pol = state.globals.get("sp2_political_events")
        if not isinstance(pol, list) or not pol:
            return
        newest = 0
        relevant = False
        for ev in pol:
            if not isinstance(ev, Mapping):
                continue
            seq: object = ev.get("sequence", 0)
            if not isinstance(seq, int) or isinstance(seq, bool):
                continue
            if seq > newest:
                newest = seq
            if seq > self._last_political_seq and (
                ev.get("country") == player or ev.get("previous") == player
            ):
                relevant = True
        if newest > self._last_political_seq:
            self._last_political_seq = newest
            if relevant and not suppressed:
                self.play_event(audio, "incoming_mail")

    def _emit_command_and_news_sfx(
        self, state: Snapshot, audio: AudioPort, player: int
    ) -> None:
        emitted_cmd = False
        for entry in state.journal.command_results:
            cid = str(entry.get("command_id") or "")
            if not cid or cid in self._seen_commands:
                continue
            self._seen_commands.add(cid)
            if not emitted_cmd:
                self.play_event(audio, _command_sfx_key(entry))
                emitted_cmd = True
        self._emit_political_news_sfx(state, audio, player, suppressed=emitted_cmd)

    def update(self, state: Snapshot, frame: Frame) -> None:
        """Advance adaptive music mood and emit one-shot SFX for snapshot transitions."""
        audio = frame.audio
        if audio is None or not self._ensure_manifest(frame.audio_directory):
            return
        raw_player: object = state.globals.get("sp2_player_country_id")
        player = (
            raw_player
            if isinstance(raw_player, int) and not isinstance(raw_player, bool)
            else 0
        )

        mood = resolve_adaptive_mood(state, player)
        if mood != self._active_mood:
            tracks = self._moods.get(mood) or self._moods.get("main")
            if tracks:
                audio.play_playlist(tracks)
            self._active_mood = mood

        if not self._initialized:
            self._baseline(state)
            return

        if self._emit_nuclear_sfx(state, audio, player) is None:
            self._emit_command_and_news_sfx(state, audio, player)
