"""Bounded player history of trade, treaty and war responses."""

import polars as pl
from src.shared.state import GameState

_LIMIT = 128
_SCHEMA = {
    "sequence": pl.Int64,
    "game_minute": pl.Int64,
    "player_country": pl.Int64,
    "responder_country": pl.Int64,
    "kind": pl.String,
    "proposal_id": pl.Int64,
    "outcome": pl.String,
    "proposal_name": pl.String,
    "refusal": pl.String,
}


def append_response(
    state: GameState,
    *,
    player: int,
    responder: int,
    kind: str,
    proposal: int,
    outcome: str,
    proposal_name: str | None = None,
    refusal: str | None = None,
) -> None:
    sequence = state.globals.get("sp2_response_sequence", 0)
    if type(sequence) is not int or sequence < 0:
        raise ValueError("Invalid response sequence")
    sequence += 1
    row = pl.DataFrame(
        [
            (
                sequence,
                state.time.total_minutes,
                player,
                responder,
                kind,
                proposal,
                outcome,
                proposal_name,
                refusal,
            )
        ],
        schema=_SCHEMA,
        orient="row",
    )
    history = state.tables.get("sp2_response_history")
    # Earlier checkpoints store the same seven leading fields. A diagonal
    # append keeps their original replies without inventing missing reasons.
    state.update_table(
        "sp2_response_history",
        row if history is None else pl.concat([history, row], how="diagonal").tail(_LIMIT),
    )
    state.globals["sp2_response_sequence"] = sequence
