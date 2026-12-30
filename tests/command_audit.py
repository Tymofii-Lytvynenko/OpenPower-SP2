"""Observe the real domain transactions in pytest. Keep gameplay code untouched."""

import copy
import json
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from multiprocessing.reduction import ForkingPickler
from pathlib import Path

import polars as pl
from command_catalog import DISPATCH, operations
from sp2 import economy_orders, interactive
from sp2.controllers import OBJECTIVES, restore_pending
from sp2.domestic import BudgetAction, DomesticAction
from sp2.systems.sp2_military import execute_military_action
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GameState

_ERRORS = (AssertionError, ArithmeticError, AttributeError, LookupError, TypeError, ValueError,
           RuntimeError, pl.exceptions.PolarsError)
_PENDING = {entry.command for entry in OBJECTIVES.values()} | {BudgetAction}


def _expected():
    for factory, _, names in DISPATCH.values():
        for name in names:
            yield f"{factory.__name__}.{name}"
    for name in operations(economy_orders):
        yield f"TradeAction.{name}"
    for obj in vars(interactive).values():
        if (isinstance(obj, type) and issubclass(obj, GameAction) and obj.__module__.startswith("sp2.")
                and "actor_country_id" in obj.__dataclass_fields__ and "action_type" not in obj.__dataclass_fields__):
            yield obj.__name__


def _check_state(left, right):
    assert left.tables.keys() == right.tables.keys(), "table inventory"
    for name, frame in left.tables.items():
        other = right.tables[name]
        assert frame.schema == other.schema and frame.equals(other), name
    for name in ("globals", "time", "system_state", "determinism", "events", "journal", "current_actions", "table_revisions"):
        assert getattr(left, name) == getattr(right, name), name


def _replay(handler, opening, order, options):
    apply = atomic(handler)

    def run(command):
        game = GameState()
        game.restore_checkpoint(copy.deepcopy(opening))
        inputs = copy.deepcopy(options)
        result = apply(game, command, **inputs)
        rng = inputs.get("rng")
        stream = rng.export_state() if hasattr(rng, "export_state") else None
        return result, game.create_checkpoint(), stream

    original, expected, source_rng = run(order)
    if not original.accepted:
        raise AssertionError("accepted order did not reproduce")
    # Player orders travel through the multiprocessing queue. Only controller
    # payloads also cross the JSON checkpoint boundary.
    decoded = ForkingPickler.loads(ForkingPickler.dumps(order))
    variants = {"IPC": decoded}
    if type(order) in _PENDING:
        factory = DomesticAction if isinstance(order, BudgetAction) else type(order)
        variants["JSON"] = restore_pending(factory, json.loads(json.dumps(asdict(order), allow_nan=False)))
    for channel, variant in variants.items():
        result, restored, loaded_rng = run(variant)
        assert result == original, f"receipt after {channel}"
        assert source_rng == loaded_rng, f"random stream after {channel}"
        _check_state(expected, restored)
    invalid, unchanged, _ = run(replace(decoded, player_id=""))
    assert not invalid.accepted, "empty principal accepted"
    _check_state(opening, unchanged)
    return len(variants)


class CommandAudit:
    """Replay the first accepted example per action and populated field set in each test."""

    def __init__(self):
        self.counts = defaultdict(Counter)
        self.expected = set(_expected())
        for key in self.expected:
            self.counts[key] = Counter()
        self.examples = defaultdict(dict)
        self.pending = {}
        self.problems = []
        self.test = None
        self.code = execute_military_action.__code__
        self.tool = None
        self.path = Path(tempfile.mkdtemp(prefix="SP2-command-audit-")) / "coverage.json"

    def pytest_collection_finish(self):
        # All @atomic entry points share the same wrapper code. Local events
        # keep rendering, simulation loops and assertion helpers uninstrumented.
        if hasattr(sys, "monitoring"):
            api = sys.monitoring
            self.tool = next(i for i in (3, 4, 2, 1, 0, 5) if api.get_tool(i) is None)
            api.use_tool_id(self.tool, "SP2 command audit")
            api.register_callback(self.tool, api.events.PY_RETURN, self._returned)
            api.set_local_events(self.tool, self.code, api.events.PY_RETURN)
        else:
            if sys.getprofile() is not None:
                raise RuntimeError("Command audit needs an unused profiler on Python 3.11")
            sys.setprofile(self._profile)

    def _returned(self, code, offset, result):
        if self.test is not None:
            self._record(sys._getframe(1).f_locals, result)

    def _profile(self, frame, event, arg):
        if self.test is not None and event == "return" and frame.f_code is self.code and arg is not None:
            self._record(frame.f_locals, arg)

    def _record(self, data, result):
        args = data["args"]
        kwargs = data["kwargs"]
        order = args[0] if args else kwargs.get("action", kwargs.get("order"))
        if not isinstance(order, GameAction) or not hasattr(result, "accepted"):
            return
        key = type(order).__name__
        if hasattr(order, "action_type"):
            tag = order.action_type
            if not isinstance(tag, str) or not tag.isidentifier():
                tag = "<malformed>"
            key += "." + tag
        stats = self.counts[key]
        if not result.accepted:
            stats["rejected"] += 1
            self.examples[key].setdefault("rejected", self.test_name)
            return
        stats["accepted"] += 1
        # Retain no full worlds past the current test and write no payloads.
        fields = tuple(k for k, value in vars(order).items() if value)
        shape = (key, fields, getattr(order, "field", None), getattr(order, "treaty_type", None))
        if shape in self.pending:
            return
        try:
            options = copy.deepcopy({k: v for k, v in kwargs.items() if k not in ("action", "order")})
            if data["saved"] is not None:
                options["rng"].import_state(copy.deepcopy(data["saved"]))
            self.pending[shape] = (
                data["handler"], copy.deepcopy(data["checkpoint"]), copy.deepcopy(order), options,
            )
        except _ERRORS as error:
            self._failure(key, error)

    def _failure(self, key, error):
        self.problems.append((self.test_name, key, type(error).__name__, str(error)[:120]))

    def pytest_runtest_logstart(self, nodeid):
        self.test = self.test_name = nodeid

    def pytest_runtest_logfinish(self):
        self.test = None
        for (key, *_), inputs in self.pending.items():
            try:
                channels = _replay(*inputs)
                self.counts[key]["replayed"] += 1
                self.examples[key].setdefault("replayed", self.test_name)
                if channels == 2:
                    self.counts[key]["json"] += 1
            except _ERRORS as error:
                self._failure(key, error)
        self.pending.clear()

    def pytest_sessionfinish(self, session):
        if self.tool is not None:
            api = sys.monitoring
            api.set_local_events(self.tool, self.code, 0)
            api.register_callback(self.tool, api.events.PY_RETURN, None)
            api.free_tool_id(self.tool)
        elif not hasattr(sys, "monitoring") and sys.getprofile() == self._profile:
            sys.setprofile(None)
        totals = sum(self.counts.values(), Counter())
        gaps = sorted(name for name in self.expected if not self.counts[name]["replayed"])
        missing_rejections = sorted(name for name in self.expected if not self.counts[name]["rejected"])
        report = {
            "expected": sorted(self.expected), "counts": self.counts, "totals": totals,
            "no_successful_replay": gaps, "no_rejection": missing_rejections,
            "examples": self.examples, "problems": self.problems,
        }
        self.path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal:
            terminal.write_line("")
            terminal.write_line(f"SP2 COMMANDS {dict(totals)}. Report {self.path}")
            terminal.write_line(f"Without rejection: {', '.join(missing_rejections) or 'none'}")
            terminal.write_line(f"Without successful replay: {', '.join(gaps) or 'none'}")
            for problem in self.problems[:10]:
                terminal.write_line(str(problem))
        if session.exitstatus == 0 and (self.problems or gaps or missing_rejections or not totals["replayed"]):
            session.exitstatus = 1
