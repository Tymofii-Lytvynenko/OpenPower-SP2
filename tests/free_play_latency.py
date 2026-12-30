"""Opt-in local IPC timing probe. Run from the engine root with PYTHONPATH set to it."""

import json
import multiprocessing as mp
import statistics
import time
from argparse import ArgumentParser
from math import isfinite
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from time import perf_counter as now

from src.client.client_session import ClientSessionProxy
from src.server import server_process as server
from src.shared.actions import ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.config import GameConfig
from src.shared.events import JournalState


def worker(config, actions, snapshots, progress, acknowledgements, trace_path, save_name):
    # Instrument only this child. The clock, server, command pipeline and
    # acknowledged publisher still execute their production implementations.
    data = []
    journal = JournalState.append_command_result
    tick = server.ModuleSession.tick
    encode = server.StateSnapshotEncoder.encode
    consume = server.FixedStepClock.consume
    batch_size = 0

    def record(self, result):
        journal(self, result)
        data.append(
            ("receipt", now(), result["command_id"], result["tick"], result["status"])
        )

    def step(self, dt):
        start = now()
        before = self.state.time.total_minutes
        review_before = self.state.globals.get("sp2_next_membership_review")
        tick(self, dt)
        data.append(
            (
                "tick",
                now(),
                self._tick,
                start,
                self.state.time.total_minutes != before,
                self.state.time.is_paused,
                batch_size,
                self.state.globals.get("sp2_next_membership_review") != review_before,
            )
        )

    def packet(self, state, *args, **kwargs):
        start = now()
        value = encode(self, state, *args, **kwargs)
        data.append(("encode", now(), self.sequence, start))
        return value

    def batch(self, dt):
        nonlocal batch_size
        result = consume(self, dt)
        batch_size = len(result)
        data.append(("batch", now(), batch_size, dt))
        return result

    JournalState.append_command_result = record
    server.ModuleSession.tick = step
    server.StateSnapshotEncoder.encode = packet
    server.FixedStepClock.consume = batch
    try:
        server.run_server_process(
            config,
            actions,
            snapshots,
            progress,
            save_name=save_name,
            player_tag=None if save_name else "1",
            snapshot_ack_queue=acknowledgements,
        )
    finally:
        trace_path.write_text(json.dumps(data), encoding="utf-8")


def sample(root: Path, seconds: float = 22.0, checkpoint: Path | None = None, *, speed: int = 5):
    save_name = None
    if checkpoint is not None:
        save_name = "baseline"
        # Load a detached copy so all traffic and autosaves stay in this profile.
        copytree(checkpoint, root / "sp2" / "saves" / save_name)
    config = GameConfig(
        Path.cwd(), requested_mods=["sp2"], user_data_dir=root, cache_dir=root / "cache"
    )
    assert config.active_mods == ["sp2"]
    queues = (mp.Queue(), mp.Queue(2), mp.Queue(), mp.Queue())
    trace_path = root / "trace.json"
    process = mp.Process(target=worker, args=(config, *queues, trace_path, save_name), daemon=True)
    process.start()
    client = ClientSessionProxy(None, *queues, process)
    sent, seen, intervals = {}, {}, []

    def send(action):
        timestamp = now()
        key = client.receive_action(action)
        sent[key] = timestamp
        return key

    previous = started = now()
    begin = finish = None
    deadline = started + 100
    try:
        while now() < deadline:
            time.sleep(max(0, 1 / 60 - (now() - previous)))
            current = now()
            client.tick(current - previous)
            if begin is not None:
                intervals.append(current - previous)
            previous = current
            if process.exitcode is not None or client.system_errors:
                raise RuntimeError((process.exitcode, client.system_errors))
            if not client.state:
                continue
            for receipt in client.state.journal.command_results:
                seen.setdefault(receipt["command_id"], now())
            if begin is None:
                begin = now()
                deadline = begin + seconds + 30
                print(
                    "speed", speed, "restored", bool(checkpoint),
                    "start minute", client.state.time.total_minutes,
                    "foreign management", bool(client.state.globals.get("sp2_foreign_management")),
                    flush=True,
                )
                next_send = begin + 0.25
                send(ActionSetGameSpeed(PLAYER, speed))
                send(ActionSetPaused(PLAYER, False))
            elif finish:
                if finish in seen:
                    break
            elif now() - begin >= seconds:
                finish = send(ActionSetPaused(PLAYER, True))
            elif now() >= next_send:
                send(ActionSetGameSpeed(PLAYER, speed))
                next_send += 0.173
        assert finish in seen and client.state.time.is_paused
        assert sent.keys() <= seen.keys()
        print("end minute", client.state.time.total_minutes)
    finally:
        client.shutdown()
    data = json.loads(trace_path.read_text(encoding="utf-8"))
    steps = {r[2]: r for r in data if r[0] == "tick"}
    results = {r[2]: r for r in data if r[0] == "receipt"}
    assert all(results[key][4] == "executed" for key in sent)
    print("requests", len(sent), "visible", len(sent.keys() & seen.keys()))
    print("sample count median p95 max (ms)")

    def summary(label, times):
        values = sorted(t * 1000 for t in times)
        if values:
            print(
                label,
                len(values),
                *(
                    round(v, 2)
                    for v in (
                        statistics.median(values),
                        values[int(0.95 * len(values))],
                        max(values),
                    )
                ),
            )

    keys = list(sent)[2:-1]
    summary("client polling interval", intervals)
    summary("send to receipt", [results[k][1] - sent[k] for k in keys])
    summary("receipt to client", [seen[k] - results[k][1] for k in keys])
    summary("send to client", [seen[k] - sent[k] for k in keys])
    for day in (False, True):
        summary(
            f"step day={day}",
            [r[1] - r[3] for r in steps.values() if r[4] == day and not r[5]],
        )
        summary(
            f"send to receipt day={day}",
            [results[k][1] - sent[k] for k in keys if steps[results[k][3]][4] == day],
        )
        summary(
            f"send to client day={day}",
            [seen[k] - sent[k] for k in keys if steps[results[k][3]][4] == day],
        )
    summary(
        "send to client catch-up batch",
        [seen[k] - sent[k] for k in keys if steps[results[k][3]][6] > 1],
    )
    reviews = [row for row in steps.values() if row[7]]
    summary("step membership review", [row[1] - row[3] for row in reviews])
    # A catch-up command can be acknowledged in a later tick of the same batch.
    summary(
        "send to client overlapping membership review",
        [seen[k] - sent[k] for k in keys if any(sent[k] <= row[1] and seen[k] >= row[3] for row in reviews)],
    )
    summary("encode", [r[1] - r[3] for r in data if r[0] == "encode" and r[1] >= begin])
    print(
        "extra catch-up steps", sum(max(0, r[2] - 1) for r in data if r[0] == "batch")
    )
    print("pause ms", round((seen[finish] - sent[finish]) * 1000, 2))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--speed", type=int, choices=(4, 5), default=5)
    parser.add_argument("--seconds", type=float, default=22.0, help="Duration after the first snapshot")
    parser.add_argument("--checkpoint", type=Path, help="Saved SP2 slot directory containing meta.json and tables")
    args = parser.parse_args()
    if not isfinite(args.seconds) or args.seconds <= 0:
        parser.error("--seconds must be positive and finite")
    if args.checkpoint and not ((args.checkpoint / "meta.json").is_file() and (args.checkpoint / "tables").is_dir()):
        parser.error("--checkpoint must name a saved SP2 slot directory")
    with TemporaryDirectory() as directory:
        sample(Path(directory), args.seconds, args.checkpoint, speed=args.speed)
