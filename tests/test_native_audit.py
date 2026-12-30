"""Regression checks for input evidence without a graphics context."""

import json
import sys
from types import SimpleNamespace

import pytest
import run_native_audit
from native_audit import NativeAudit, summarize
from native_roster import double_click_interval
from run_native_audit import losses, matrix_gaps


class Proxy:
    def __init__(self):
        self.state = SimpleNamespace(
            table_revisions={"countries": 1}, journal=SimpleNamespace(command_results=[])
        )
        self.sent = []

    def receive_action(self, action):
        self.sent.append(action)
        return str(len(self.sent))


class Order:
    action_type = "apply"
    player_id = "human"


def result(**changes):
    return dict({
        "command_id": "1", "actor_id": "human", "action_type": "Order", "status": "executed",
    }, **changes)


def widget(key, **changes):
    return dict({
        "id": key, "visible": True, "enabled": True, "present": True, "interactive": True,
    }, **changes)


def test_detect_new_controls_and_only_close_one_unambiguous_window():
    audit = NativeAudit()
    background = audit.sample([widget("hud.close")])
    widgets = [
        widget("hud.close"), widget("editor.close"), widget("editor.apply", enabled=False),
        widget("hidden", visible=False), widget("text", interactive=False), widget("gone", present=False),
    ]
    assert audit.panel("editor", widgets, background) == "editor.close"
    assert audit.panels["editor"] == ["editor.close"]
    assert not audit.panel("modal", [*widgets, widget("modal.close")], background)
    audit.start({"op": "click", "target": "editor.close"})
    audit.delivered()
    totals = summarize([audit.report(True)])
    assert totals["disabled_only"] == ["editor.apply"]
    assert totals["enabled_untested"] == ["hud.close", "modal.close"]
    assert totals["untested_by_panel_frame"] == {"editor": [], "modal": ["modal.close"]}
    assert not totals["executed_during_input"]


def test_receipts_are_session_scoped_delayed_and_not_reused_after_restore():
    audit = NativeAudit()
    old, new = Proxy(), Proxy()
    old.state.journal.command_results.append(result())
    original = Proxy.receive_action
    action = Order()
    with audit.observe(Proxy):
        audit.start({"op": "click", "target": "apply"})
        assert old.receive_action(action) == "1"
        audit.delivered()
        assert audit.matches(old, result())
        assert not audit.matches(new, result())
        assert not audit.matches(old, result(actor_id="foreign"))
        audit.start({"op": "input", "target": "name", "value": "private value"})
        assert not audit.matches(old, result())
        assert new.receive_action(action) == "1"
        audit.delivered()
        old.state.journal.command_results.extend([result(actor_id="foreign"), result(command_id="2")])
        new.state.journal.command_results.append(result(status="rejected"))
        audit.collect()
        assert [row["status"] for row in audit.commands] == ["pending", "rejected"]
        old.state.journal.command_results.append(result())
        old.state.table_revisions["countries"] += 1
    assert Proxy.receive_action is original
    assert old.sent == new.sent == [action]
    report = audit.report(True)
    assert "private value" not in json.dumps(report)
    assert report["commands"][0]["revised_tables"] == ["countries"]
    assert summarize([report])["executed_during_input"] == {"apply": {"Order.apply": 1}}


@pytest.mark.parametrize("receipt", [None, result(action_type="Other")])
def test_unverified_scenarios_cannot_establish_coverage(receipt):
    proxy = Proxy()
    audit = NativeAudit()
    audit.sent(proxy, Order(), "1")
    if receipt:
        proxy.state.journal.command_results.append(receipt)
    with pytest.raises(ValueError, match="Unverified"):
        summarize([audit.report(True)])
    with pytest.raises(ValueError, match="Incomplete"):
        summarize([audit.report(False)])


def test_baseline_detects_same_click_with_missing_command_in_one_scenario():
    audit = NativeAudit()
    audit.start({"op": "click", "target": "apply"})
    audit.delivered()
    click = summarize([audit.report(True)])
    proxy = Proxy()
    audit = NativeAudit()
    audit.start({"op": "click", "target": "apply"})
    audit.sent(proxy, Order(), "1")
    audit.delivered()
    proxy.state.journal.command_results.append(result())
    report = audit.report(True)
    full = summarize([report])
    previous = {"first": full, "second": full}
    assert losses(previous, {"first": click, "second": full}) == [
        ["first", "verified_operations", "Order.apply", 1, 0],
        ["first", "command", "apply", "Order.apply", 1, 0]
    ]
    prior = summarize([report] * 4)
    dropped = summarize([report] * 3)
    assert losses({"laws": prior}, {"laws": dropped}) == [
        ["laws", "verified_operations", "Order.apply", 4, 3],
        ["laws", "targeted", "apply", 4, 3],
        ["laws", "command", "apply", "Order.apply", 4, 3],
    ]
    assert losses(previous, {"first": full}) == [["second", "scenario"]]
    alias = dict(full, closed={"laws": "laws.close", "migration": "laws.close"})
    assert losses({"both": alias}, {"both": dict(full, closed={"laws": "laws.close"})}) == [
        ["both", "close", "migration", "laws.close"]
    ]


def test_key_input_credits_only_exact_executed_operation():
    proxy = Proxy()
    audit = NativeAudit()
    audit.start({"op": "key", "key": "enter"})
    audit.sent(proxy, Order(), "1")
    audit.delivered()
    proxy.state.journal.command_results.append(result())
    totals = summarize([audit.report(True)])
    assert not totals["executed_during_input"] and not totals["targeted"]
    matrix = {
        "expected": ["Order.apply", "Order.cancel"], "no_successful_replay": [],
        "no_rejection": [], "problems": [],
    }
    assert matrix_gaps(totals, matrix) == ["Order.cancel"]
    matrix["problems"].append("replay failure")
    with pytest.raises(ValueError, match="passing command matrix"):
        matrix_gaps(totals, matrix)


def test_batch_finishes_remaining_cases_and_rejects_lost_coverage(tmp_path, monkeypatch):
    calls = []

    def scenario(name, folder, size):
        calls.append(name)
        if name == "rates":
            return None
        return NativeAudit().report(True)

    audit = NativeAudit()
    audit.start({"op": "click", "target": "trade.send"})
    audit.delivered()
    baseline = tmp_path / "previous.json"
    baseline.write_text(json.dumps(run_native_audit.build_summary(
        {"trade": audit.report(True)}, "1440x900", {}, None
    )), encoding="utf-8")
    monkeypatch.setattr(run_native_audit, "mkdtemp", lambda prefix: str(tmp_path))
    monkeypatch.setattr(run_native_audit, "run_case", scenario)
    monkeypatch.setattr(sys, "argv", ["audit", "--cases", "rates", "trade", "--baseline", str(baseline)])
    assert run_native_audit.main() == 1
    assert calls == ["rates", "trade"]
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["failed"] == ["rates"]
    assert summary["lost"] == [["trade", "targeted", "trade.send", 1, 0]]


@pytest.mark.parametrize("releases", [
    [], [("row", 0)], [("row", 0), ("other", 0.1)], [("row", 0), ("row", 0.4)],
    [("row", 0), ("row", 0.1), ("row", 0.2)],
])
def test_double_click_requires_two_timely_hits_on_same_row(releases):
    with pytest.raises(AssertionError):
        double_click_interval("row", releases)


def test_double_click_counts_as_one_gesture():
    audit = NativeAudit()
    audit.start({"op": "double_click", "target": "row"})
    assert double_click_interval("row", [("row", 0), ("row", 0.399)]) == 0.399
    audit.delivered()
    assert summarize([audit.report(True)])["targeted"] == {"row": 1}
