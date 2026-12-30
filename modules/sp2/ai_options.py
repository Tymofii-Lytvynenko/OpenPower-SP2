"""An explicit session setting, independent of administration grants."""

import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from sp2.authority import authorized
from src.shared.actions import GameAction
from src.shared.headless import ActionOutcome
from src.shared.state import GameState

KEY = "sp2_ai_aggressiveness"
DEFAULT_LEVEL = 0.5
_PROFILE = "ai_options.json"


@dataclass
class ChangeAIAggressiveness(GameAction):
    level: float


def checked_level(value: object) -> float:
    if type(value) not in (float, int) or not 0 <= value <= 1:
        raise ValueError("AI aggressiveness must be between zero and one.")
    return float(value)


def initial_level(directory: Path, imported: object) -> float:
    try:
        profile = json.loads((directory / _PROFILE).read_bytes())
        if isinstance(profile, dict) and KEY in profile:
            return checked_level(profile[KEY])
    except (OSError, ValueError):
        # A damaged per-user preference must not block a new game.
        pass
    return checked_level(imported)


def change_level(state: GameState, directory: Path, action: ChangeAIAggressiveness) -> ActionOutcome:
    data = state.globals
    if action.player_id != data["sp2_player_id"] or not authorized(
        state, action.player_id, data["sp2_player_country_id"]
    ):
        return ActionOutcome(False, "Only the session owner can change AI aggressiveness.")
    level = checked_level(action.level)
    if level == data.get(KEY, DEFAULT_LEVEL):
        return ActionOutcome(False, "AI aggressiveness is already at this level.")
    # Publish only after persistence succeeds. No installed BYOD file is writable here.
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temporary:
        staged = Path(temporary) / _PROFILE
        staged.write_text(json.dumps({KEY: level}), encoding="utf-8")
        staged.replace(directory / _PROFILE)
    data[KEY] = level
    return ActionOutcome(True, "AI aggressiveness updated")
