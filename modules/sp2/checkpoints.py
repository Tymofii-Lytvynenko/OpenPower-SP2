"""Portable slot names and automatic saves isolated from manual checkpoints."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from src.core.saves import save_backup_path
from src.shared.actions import ActionSaveGame


def checkpoint_name(name: str) -> str:
    # Keep slot names portable to Windows across authoring platforms.
    if (
        not isinstance(name, str)
        or name != name.strip()
        or not re.fullmatch(r"[\w -]{1,64}", name)
        or re.fullmatch(r"(?:CON|PRN|AUX|NUL|(?:COM|LPT)[0-9¹²³])", name, re.IGNORECASE)
    ):
        raise ValueError("Invalid checkpoint name. Use 1–64 letters, numbers, spaces, '_' or '-'.")
    return name


@dataclass
class AutoCheckpoint(ActionSaveGame):
    """A scheduled request never carries a user's overwrite confirmation."""

    def __post_init__(self) -> None:
        if checkpoint_name(self.save_name).casefold() == "quick":
            raise ValueError("The name quick is reserved for F3.")


def validate_autosave_target(target: Path) -> None:
    if target.name.casefold() == "quick":
        raise ValueError("The name quick is reserved for F3.")
    # SaveWriter retires the recovery copy on commit even when the primary is missing.
    for generation in (target, save_backup_path(target.parent, target.name)):
        _require_automatic(generation, target.name)


def _require_automatic(target: Path, name: str) -> None:
    if not target.exists():
        return
    try:
        metadata = json.loads((target / "meta.json").read_bytes())
    except (OSError, ValueError) as error:
        raise ValueError("Cannot verify the existing autosave.") from error
    data = metadata.get("globals") if isinstance(metadata, dict) else None
    display = data.get("checkpoint_display") if isinstance(data, dict) else None
    if not isinstance(display, dict) or display.get("automatic") is not True:
        raise ValueError(f"Choose a different autosave name. '{name}' is a manual checkpoint.")
