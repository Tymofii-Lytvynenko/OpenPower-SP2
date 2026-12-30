"""Shared pytest bootstrap.

Pins Polars to a single thread before polars is imported. The suite runs
serially and its frames are small, so thread-pool synchronisation costs more
than parallelism gains (measured 18.0 s vs 20.2 s on 12 cores). Authoritative
state is thread-count independent: fingerprints are identical at 1 thread and
at the default pool size.
"""

import os

os.environ.setdefault("POLARS_MAX_THREADS", "1")


def pytest_addoption(parser):
    parser.addoption("--sp2-command-matrix", action="store_true", help="Audit accepted SP2 transactions")


def pytest_configure(config):
    if config.getoption("--sp2-command-matrix"):
        from command_audit import CommandAudit

        config.pluginmanager.register(CommandAudit(), "sp2-command-matrix")
