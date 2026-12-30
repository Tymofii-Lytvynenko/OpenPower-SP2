"""SP2's country selection is opaque to the engine and never saved as a player ID."""

import os


def management_default() -> bool:
    # The launch toggle and bare/direct selections share this default. An
    # explicit environment value of 0 still selects a manual new game.
    return os.getenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1") == "1"


def encode_selection(country: str, managed: bool) -> str:
    return f"{country}:{'ai' if managed else 'manual'}"


def decode_selection(selection: str | None) -> tuple[str | None, bool]:
    # Direct launches and older clients send a bare country ID.
    if selection is None or ":" not in selection:
        return selection, management_default()
    country, _, mode = selection.partition(":")
    if not country.isascii() or not country.isdecimal() or mode not in ("ai", "manual"):
        raise ValueError("Invalid Free Play selection")
    return country, mode == "ai"
