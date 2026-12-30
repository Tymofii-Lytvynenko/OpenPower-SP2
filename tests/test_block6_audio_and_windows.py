"""Block 6 SP2 tests: BYOD audio catalog/controller, Population Growth map, and Free Play windows."""

from __future__ import annotations

import json
import struct
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.audio_controller import SP2AudioController, resolve_adaptive_mood
from sp2.byod_assets import build_sp2_audio_assets
from sp2.free_play_windows import (
    RegionControlChangePopup,
    SaveConfirmationPrompt,
    SmallUnitInfoOverlay,
    StrategicAlertModal,
    StrategicNewsBar,
    latest_strategic_headline,
)
from sp2.map_modes import MODES, ThematicMaps, country_ranking
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
)
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_PREPARING_MISSION,
)
from sp2_importer.audio_assets import build_audio_assets
from sp2_importer.discovery import SP2Installation, discover_sp2_installation


def _write_synthetic_glm(path: Path, files: list[tuple[str, str, bytes]]) -> None:
    """Write a minimal valid uncompressed Golem .glm archive for testing."""
    by_dir: dict[str, list[tuple[str, bytes]]] = {}
    for dname, fname, data in files:
        by_dir.setdefault(dname, []).append((fname, data))

    header = bytearray()
    header.extend(struct.pack("<I", len(by_dir)))
    # Reserve placeholder offsets and patch after header size is known.
    offset_positions: list[tuple[int, bytes]] = []
    for dname, items in by_dir.items():
        db = dname.encode("latin1") + b"\x00"
        header.extend(struct.pack("<I", len(db)))
        header.extend(db)
        header.extend(struct.pack("<I", len(items)))
        for fname, payload in items:
            fb = fname.encode("latin1") + b"\x00"
            header.extend(struct.pack("<I", len(fb)))
            header.extend(fb)
            pos = len(header)
            header.extend(struct.pack("<QQB", 0, len(payload), 0))
            offset_positions.append((pos, payload))

    blob = bytearray(header)
    for pos, payload in offset_positions:
        off = len(blob)
        struct.pack_into("<QQ", blob, pos, off, len(payload))
        blob.extend(payload)
    path.write_bytes(bytes(blob))


def _fake_ui(
    clicks: set[str] | None = None, toggles: dict[str, tuple[bool, bool]] | None = None
):
    clicks = clicks or set()
    toggles = toggles or {}
    recorded: list[tuple[object, ...]] = []

    class _Slots:
        def frame(self, slot: str) -> None:
            recorded.append(("frame", slot))

        def text(self, slot: str, value: object, **kwargs) -> None:
            recorded.append(("text", slot, value, kwargs.get("test_id")))

        def meter(self, slot: str, frac: float, color: object, **kwargs) -> None:
            recorded.append(("meter", slot, round(frac, 3)))

        def button(self, slot: str, label: str, test_id: str, **kwargs) -> bool:
            recorded.append(("button", slot, label, test_id))
            return test_id in clicks

        def toggle(self, slot: str, value: bool, test_id: str, **kwargs):
            recorded.append(("toggle", slot, value, test_id))
            return toggles.get(test_id, (False, value))

    class _UI:
        def viewport_width(self) -> float:
            return 1280.0

        def viewport_height(self) -> float:
            return 720.0

        @contextmanager
        def window(self, title: str, **kwargs):
            recorded.append(
                ("window", title, kwargs.get("layout_template"), kwargs.get("test_id"))
            )
            yield True

        def slots(self, template: str) -> _Slots:
            return _Slots()

    return _UI(), recorded


def _base_state() -> SimpleNamespace:
    return SimpleNamespace(
        time=SimpleNamespace(total_minutes=1440, is_paused=False, speed_level=1),
        globals={
            "sp2_player_country_id": 1,
            "sp2_political_events": [],
            "sp2_nuclear_stats": {},
        },
        journal=SimpleNamespace(command_results=[]),
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "code": ["USA", "CAN", "RUS"],
                    "name": ["United States", "Canada", "Russia"],
                    "activated": [True, True, True],
                    "military_rank": [1, 10, 2],
                    "birth_rate": [0.015, 0.010, 0.009],
                    "death_rate": [0.008, 0.007, 0.014],
                    "immigration_level": [0.004, 0.008, 0.001],
                    "emigration_level": [0.001, 0.001, 0.002],
                    "immigration_closed": [False, True, False],
                    "emigration_closed": [False, False, False],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20, 30],
                    "country_id": [1, 2, 3],
                    "military_owner_id": [1, 2, 3],
                }
            ),
        },
    )


# ---------------------------------------------------------------------------
# 1. BYOD Audio Catalog & SP2AudioController
# ---------------------------------------------------------------------------


def test_build_audio_assets_extracts_sfx_and_parses_adaptive_music(tmp_path: Path):
    mod_dir = tmp_path / "MODS" / "SP2"
    mod_dir.mkdir(parents=True)
    _write_synthetic_glm(
        mod_dir / "sp2.glm",
        [
            ("./data/Sounds/Interface/", "confirm_order_a.wav", b"RIFF-CONFIRM"),
            ("./data/Sounds/Strategic/", "nuclear_launch_a.wav", b"RIFF-NUKE"),
        ],
    )
    music_dir = mod_dir / "data" / "adaptivemusic" / "Main" / "M031010ccT"
    music_dir.mkdir(parents=True)
    track = music_dir / "031010ccT1.wav"
    track.write_bytes(b"RIFF-MAIN")
    (mod_dir / "data" / "adaptivemusic" / "AdaptiveMusics.xml").write_text(
        "<AdaptiveMusics><Main><M031010cct><FadeIn>8</FadeIn><T1>031010ccT1.wav</T1></M031010cct></Main></AdaptiveMusics>",
        encoding="latin1",
    )

    install = SP2Installation(
        root=tmp_path,
        mod_dir=mod_dir,
        mod_id="SP2",
        mod_name="SP2",
        version="1.5.7",
        signature="test",
        is_supported_version=True,
    )
    cache = tmp_path / "cache"
    out = build_audio_assets(cache, installation=install)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["all_sfx_count"] == 2
    assert (out / manifest["sfx"]["confirm_order"]).read_bytes() == b"RIFF-CONFIRM"
    assert (out / manifest["sfx"]["nuclear_launch"]).read_bytes() == b"RIFF-NUKE"
    assert manifest["moods"]["main"] == [str(track.resolve())]
    # Second build hits existing content-addressed cache directly.
    assert build_audio_assets(cache, installation=install) == out


def test_byod_real_installation_audio_catalog(tmp_path: Path):
    try:
        discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local BYOD SP2 installation unavailable")
    out = build_sp2_audio_assets(tmp_path)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["all_sfx_count"] == 68
    assert {"main", "winning", "loosing", "sneaky", "nuclear"} <= set(manifest["moods"])
    assert sum(len(v) for v in manifest["moods"].values()) == 94


def test_audio_controller_mood_transitions_and_sfx_cues(tmp_path: Path):
    audio_dir = tmp_path / "audio"
    (audio_dir / "sfx").mkdir(parents=True)
    for name in (
        "confirm.wav",
        "invalid.wav",
        "move.wav",
        "warn.wav",
        "strike.wav",
        "mail.wav",
    ):
        (audio_dir / "sfx" / name).write_bytes(b"RIFF")
    t_main = audio_dir / "main.wav"
    t_nuke = audio_dir / "nuke.wav"
    t_main.write_bytes(b"M")
    t_nuke.write_bytes(b"N")
    (audio_dir / "manifest.json").write_text(
        json.dumps(
            {
                "sfx": {
                    "confirm_order": "sfx/confirm.wav",
                    "invalid_action": "sfx/invalid.wav",
                    "military_move": "sfx/move.wav",
                    "nuclear_warning": "sfx/warn.wav",
                    "nuclear_strike": "sfx/strike.wav",
                    "incoming_mail": "sfx/mail.wav",
                },
                "moods": {"main": [str(t_main)], "nuclear": [str(t_nuke)]},
            }
        ),
        encoding="utf-8",
    )

    played_sfx: list[str] = []
    played_playlists: list[tuple[Path, ...]] = []
    audio_port = SimpleNamespace(
        play_sfx=lambda p, volume_scale=1.0: (played_sfx.append(Path(p).name), True)[1],
        play_playlist=lambda tracks: played_playlists.append(tuple(tracks)),
        play_music=Mock(),
        stop_music=Mock(),
    )

    state = _base_state()
    frame = SimpleNamespace(audio=audio_port, audio_directory=audio_dir)
    ctrl = SP2AudioController()

    # Initial frame sets baseline and starts main mood playlist without spurious SFX.
    ctrl.update(state, frame)
    assert len(played_playlists) == 1 and played_playlists[-1] == (t_main,)
    assert played_sfx == []

    # Executed move command plays military_move SFX.
    state.journal.command_results.append(
        {"command_id": "c1", "status": "executed", "action": "move_group"}
    )
    ctrl.update(state, frame)
    assert played_sfx == ["move.wav"]

    # Rejected command plays invalid_action SFX.
    state.journal.command_results.append(
        {"command_id": "c2", "status": "rejected", "action": "move_group"}
    )
    ctrl.update(state, frame)
    assert played_sfx[-1] == "invalid.wav"

    # Incoming nuclear launch switches mood to nuclear and plays nuclear_warning SFX.
    state.tables["sp2_launched_nukes"] = pl.DataFrame(
        {
            "missile_id": [7],
            "attacker_country_id": [3],
            "target_country_id": [1],
            "target_region_id": [10],
            "qty": [2],
        }
    )
    ctrl.update(state, frame)
    assert played_playlists[-1] == (t_nuke,)
    assert played_sfx[-1] == "warn.wav"

    # Mood resolution covers sneaky, winning, and loosing.
    del state.tables["sp2_launched_nukes"]
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {"owner_id": [1], "actual_status": [CELL_STATE_PREPARING_MISSION]}
    )
    assert resolve_adaptive_mood(state, 1) == "sneaky"
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {"owner_id": [1], "actual_status": [CELL_STATE_ACTIVE]}
    )
    state.tables["sp2_wars"] = pl.DataFrame(
        {"attacking_side": [[1]], "defending_side": [[3]]}
    )
    assert resolve_adaptive_mood(state, 1) == "winning"
    assert resolve_adaptive_mood(state, 3) == "loosing"


# ---------------------------------------------------------------------------
# 2. Population Growth (101119) Thematic Map
# ---------------------------------------------------------------------------


def test_population_growth_thematic_map_ranking_and_closed_borders():
    assert "population_growth" in MODES
    state = _base_state()
    # Net rates:
    # 1 (USA): 0.015 - 0.008 + 0.004 - 0.001 = +0.010
    # 2 (CAN, immigration_closed=True): 0.010 - 0.007 + 0.0 - 0.001 = +0.002
    # 3 (RUS): 0.009 - 0.014 + 0.001 - 0.002 = -0.006
    assert country_ranking(state, "population_growth") == (1, 2, 3)

    maps = ThematicMaps(lambda _s: {10: (1, 2, 3), 20: (4, 5, 6), 30: (7, 8, 9)})
    maps.mode = "population_growth"
    colors = maps.colors(state)
    # Highest growth (10) is red-high, lowest (30) is blue-low.
    assert colors[10][0] > colors[30][0]
    assert colors[30][2] > colors[10][2]


# ---------------------------------------------------------------------------
# 3. Missing Free Play UI Windows
# ---------------------------------------------------------------------------


def test_small_unit_info_overlay_renders_igan_breakdown():
    state = _base_state()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [101],
            "owner_id": [1],
            "region_id": [10],
            "longitude": [-77.0],
            "latitude": [38.9],
            "status": [1],
        }
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "group_id": [101, 101],
            "owner_id": [1, 1],
            "design_id": [1, 2],
            "qty": [1500, 12],
        }
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame(
        {"design_id": [1, 2], "unit_type_id": [1, 5]}
    )
    state.tables["sp2_unit_type_defs"] = pl.DataFrame(
        {"id": [1, 5], "category": [UNIT_CATEGORY_INFANTRY, UNIT_CATEGORY_GROUND]}
    )

    ui, recorded = _fake_ui()
    frame = SimpleNamespace(ui=ui, selected_unit_id="101")
    SmallUnitInfoOverlay().render(state, frame)
    texts = {rec[3]: rec[2] for rec in recorded if rec[0] == "text"}
    assert texts["small_unit_info.i.count"] == "1.5K"
    assert texts["small_unit_info.g.count"] == "12"
    assert texts["small_unit_info.a.count"] == "0"
    assert texts["small_unit_info.n.count"] == "0"


def test_region_control_change_popup_queues_only_new_player_transfers():
    state = _base_state()
    state.globals["sp2_political_events"] = [
        {"sequence": 1, "kind": "territory", "region": 10, "country": 2, "previous": 1}
    ]
    popup = RegionControlChangePopup()
    ui, recorded = _fake_ui()
    frame = SimpleNamespace(ui=ui)

    # Historical event present before session attach is not shown.
    popup.render(state, frame)
    assert recorded == []

    # Unrelated third-party transfer is ignored; player-involved transfer is shown and dismissed on OK.
    state.globals["sp2_political_events"].extend(
        [
            {
                "sequence": 2,
                "kind": "territory",
                "region": 30,
                "country": 2,
                "previous": 3,
            },
            {
                "sequence": 3,
                "kind": "territory",
                "region": 20,
                "country": 1,
                "previous": 2,
            },
        ]
    )
    ui_ok, rec_ok = _fake_ui(clicks={"region_control_change.ok"})
    popup.render(state, SimpleNamespace(ui=ui_ok))
    assert any(
        r[0] == "window" and r[2] == "Region_Control_Change_Window" for r in rec_ok
    )
    assert any(
        r[3] == "region_control_change.message" and "#20" in str(r[2])
        for r in rec_ok
        if r[0] == "text"
    )

    # Queue is empty after OK click.
    ui_after, rec_after = _fake_ui()
    popup.render(state, SimpleNamespace(ui=ui_after))
    assert rec_after == []


def test_strategic_alert_modal_retaliate_and_dismiss():
    state = _base_state()
    state.tables["sp2_launched_nukes"] = pl.DataFrame(
        {
            "missile_id": [42],
            "attacker_country_id": [3],
            "target_country_id": [1],
            "target_region_id": [10],
            "qty": [3],
        }
    )
    modal = StrategicAlertModal()
    select_target = Mock()
    open_panel = Mock()
    ui, recorded = _fake_ui(clicks={"strategic_alert.retaliate"})
    frame = SimpleNamespace(ui=ui, select_target=select_target, open_panel=open_panel)

    modal.render(state, frame)
    assert any(r[0] == "window" and r[2] == "Strategic_Alert_Window" for r in recorded)
    select_target.assert_called_once_with("3", False)
    open_panel.assert_called_once_with("MILITARY")

    # Alert stays dismissed after retaliation click.
    ui2, rec2 = _fake_ui()
    modal.render(
        state,
        SimpleNamespace(ui=ui2, select_target=select_target, open_panel=open_panel),
    )
    assert rec2 == []


def test_strategic_news_bar_goto_and_dismiss():
    state = _base_state()
    state.globals["sp2_political_events"] = [
        {"sequence": 5, "kind": "martial_on", "country": 3, "region": 30}
    ]
    headline = latest_strategic_headline(state)
    assert headline is not None and headline.key == "pol:5"

    bar = StrategicNewsBar()
    ui, recorded = _fake_ui(clicks={"strategic_news.dismiss"})
    bar.render(state, SimpleNamespace(ui=ui, focus_point=Mock()))
    assert any(r[0] == "window" and r[2] == "Strategic_News_Window" for r in recorded)

    ui2, rec2 = _fake_ui()
    bar.render(state, SimpleNamespace(ui=ui2, focus_point=Mock()))
    assert rec2 == []


def test_save_confirmation_prompt_apply_discard_and_remember():
    prompt = SaveConfirmationPrompt()
    applied = Mock()
    discarded = Mock()
    prompt.request(on_apply=applied, on_discard=discarded)
    assert prompt.pending is True

    ui, recorded = _fake_ui(
        clicks={"save_confirmation.apply"},
        toggles={"save_confirmation.remember": (True, True)},
    )
    prompt.render(SimpleNamespace(ui=ui))
    assert any(
        r[0] == "window" and r[2] == "Save_Confirmation_Window" for r in recorded
    )
    applied.assert_called_once()
    assert prompt.pending is False

    # Remembered choice auto-applies subsequent requests without opening the modal.
    second_apply = Mock()
    prompt.request(on_apply=second_apply, on_discard=discarded)
    second_apply.assert_called_once()
    assert prompt.pending is False
