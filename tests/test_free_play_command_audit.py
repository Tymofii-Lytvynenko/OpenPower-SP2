import re

from _sp2_synthetic_world import build_synthetic_sp2_world
from command_audit import _expected
from free_play_command_audit import CONTROL_ACTIONS, REVIEW, ROOT, inventory
from sp2.systems.sp2_military import SP2MilitaryAction
from test_ui_crawler_sp2 import _interactive_session


def test_review_covers_current_dispatch_inventory():
    assert set(_expected()) | CONTROL_ACTIONS == set(REVIEW), (
        "Review newly added or removed commands"
    )
    report = inventory()
    doc = (ROOT / "docs/free_play_command_audit.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([\w.]+)` \| (\w+) \|", doc, re.MULTILINE)
    assert len(rows) == len(REVIEW)
    assert dict(rows) == {
        name: item["status"] for name, item in report["commands"].items()
    }
    for name, (status, path, anchor) in REVIEW.items():
        assert status in {"ui", "gap", "unsupported"}, name
        assert anchor in (ROOT / "modules" / "sp2" / path).read_text(
            encoding="utf-8"
        ), name
    assert not [
        row
        for row in report["dynamic"]
        if row["reason"] == "literal missing from dispatch inventory"
    ]


def test_dynamic_operations_remain_visible():
    report = inventory()
    assert any(row["class"] == "TradeAction" for row in report["dynamic"])
    assert any(row["class"] == "SP2CovertAction" for row in report["dynamic"])


def test_unsupported_tags_are_rejected_at_the_interactive_boundary(tmp_path):
    session = _interactive_session(tmp_path, build_synthetic_sp2_world())
    assert {key for key, row in REVIEW.items() if row[0] != "ui"} == {
        "SP2MilitaryAction.mobilize_reserve", "SP2MilitaryAction.retreat_group",
    }
    for name, (status, _, _) in REVIEW.items():
        if status != "unsupported":
            continue
        cls, tag = name.split(".")
        assert cls == "SP2MilitaryAction"
        before = dict(session.state.table_revisions)
        outcome = session.execute(SP2MilitaryAction("player", tag, 1))
        assert (
            not outcome.accepted and outcome.message == "Unsupported military action"
        ), name
        assert session.state.table_revisions == before
