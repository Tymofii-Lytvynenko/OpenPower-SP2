"""Collect native input and command evidence without changing the game or driving new inputs."""

import json
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


class NativeAudit:
    def __init__(self):
        self.visible = set()
        self.enabled = set()
        self.panels = {}
        self.closed = {}
        self.inputs = []
        self.commands = []
        self.pending = []
        self.submissions = set()
        self.active = None

    def sample(self, widgets):
        controls = set()
        for widget in widgets:
            if not (widget["present"] and widget["interactive"] and widget["visible"]):
                continue
            key = widget["id"]
            self.visible.add(key)
            if widget["enabled"]:
                controls.add(key)
        self.enabled.update(controls)
        return controls

    def panel(self, name, widgets, background):
        controls = self.sample(widgets) - background
        self.panels[name] = sorted(controls)
        close = [key for key in controls if key.endswith(".close")]
        return close[0] if len(close) == 1 else None

    def start(self, command):
        # Only exact selectors identify a widget. Never retain typed text or drag coordinates.
        target = command.get("target")
        self.submissions.clear()
        self.active = len(self.inputs)
        self.inputs.append({
            "op": command["op"],
            "target": target if isinstance(target, str) else None,
            "passed": False,
        })

    def delivered(self):
        self.inputs[self.active]["passed"] = True
        self.active = None

    def sent(self, session, action, command_id):
        if self.active is not None:
            self.submissions.add((id(session), command_id, str(action.player_id)))
        name = type(action).__name__
        operation = getattr(action, "action_type", None)
        row = {
            "input": self.active,
            "operation": f"{name}.{operation}" if isinstance(operation, str) and operation.isidentifier() else name,
            "status": "pending",
        }
        self.commands.append(row)
        state = session.state
        self.pending.append((
            session, command_id, str(action.player_id), name, len(state.journal.command_results),
            dict(state.table_revisions), row,
        ))

    def matches(self, session, result):
        return (id(session), result["command_id"], result["actor_id"]) in self.submissions

    def collect(self):
        remaining = []
        for request in self.pending:
            session, command_id, actor, name, offset, before, row = request
            state = session.state
            if state is None:
                remaining.append(request)
                continue
            # New games can reuse IDs, and a load can restore the same journal.
            # Inspect only the submitting session's suffix, even across later inputs.
            match = next((
                r for r in state.journal.command_results[offset:]
                if r["command_id"] == command_id and r["actor_id"] == actor
            ), None)
            if match is None:
                remaining.append(request)
                continue
            row["status"] = match["status"] if match["action_type"] == name else "mismatch"
            after = state.table_revisions
            row["revised_tables"] = sorted(
                key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
            )
        self.pending = remaining

    @contextmanager
    def observe(self, proxy):
        original = proxy.receive_action

        def receive(session, action):
            command_id = original(session, action)
            self.sent(session, action, command_id)
            return command_id

        with patch.object(proxy, "receive_action", receive):
            yield

    def report(self, complete):
        self.collect()
        return {
            "complete": complete,
            "visible": sorted(self.visible),
            "enabled": sorted(self.enabled),
            "panels": self.panels,
            "closed": self.closed,
            "inputs": self.inputs,
            "commands": self.commands,
        }


@contextmanager
def record(path):
    if not path:
        yield
        return

    from src.client.client_session import ClientSessionProxy

    audit = NativeAudit()
    complete = False
    try:
        with audit.observe(ClientSessionProxy):
            yield audit
        complete = True
    finally:
        data = audit.report(complete)
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    if audit.pending or any(c["status"] == "mismatch" for c in audit.commands):
        raise AssertionError("Missing or mismatched native command results")


def summarize(reports):
    visible, enabled = set(), set()
    targeted = Counter()
    by_panel = defaultdict(set)
    executed = defaultdict(Counter)
    verified = Counter()
    closed = {}
    for report in reports:
        if not report["complete"]:
            raise ValueError("Incomplete scenario")
        visible.update(report["visible"])
        enabled.update(report["enabled"])
        closed.update(report["closed"])
        for panel, controls in report["panels"].items():
            by_panel[panel].update(controls)
        inputs = report["inputs"]
        for event in inputs:
            if event["passed"] and event["target"] and event["op"] in ("click", "double_click", "hold", "input"):
                targeted[event["target"]] += 1
        for command in report["commands"]:
            if command["status"] in ("pending", "mismatch"):
                raise ValueError("Unverified command")
            if command["input"] is not None and command["status"] == "executed":
                event = inputs[command["input"]]
                if event["passed"]:
                    verified[command["operation"]] += 1
                if event["passed"] and event["target"]:
                    executed[event["target"]][command["operation"]] += 1
    return {
        "visible": len(visible),
        "enabled": len(enabled),
        "disabled_only": sorted(visible - enabled),
        "targeted": dict(targeted),
        "verified_operations": dict(verified),
        "closed": closed,
        "enabled_untested": sorted(enabled - targeted.keys()),
        "untested_by_panel_frame": {k: sorted(v - targeted.keys()) for k, v in by_panel.items()},
        "executed_during_input": {k: dict(v) for k, v in executed.items()},
    }
