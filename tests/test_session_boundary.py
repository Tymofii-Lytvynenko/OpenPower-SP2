"""The headless game package must stay usable without application services."""

import os
import subprocess
import sys
from pathlib import Path


def test_headless_module_is_independent():
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        (str(root / "modules"), str(root.parent / "OpenPower-Core"))
    ))
    subprocess.run(
        [sys.executable, "-c", """
import sys
import sp2.session_host

for name in sys.modules:
    if name.split(".")[0] in {"arcade", "imgui_bundle", "base"} or name.startswith(
        ("modules.base", "src.server", "src.engine", "src.client", "src.modding")
    ):
        raise RuntimeError(f"Unexpected application dependency: {name}")

from pathlib import Path
from src.engine.mod_manager import ModManager
from src.shared.config import GameConfig

config = GameConfig(Path.cwd().parent / "OpenPower-Core", module_dirs=[Path("modules")],
                    requested_mods=["sp2"])
manager = ModManager(config)
manager.resolve_load_order()
runtime = manager.load_runtime()
if not runtime.systems or config.active_mods != ["sp2"]:
    raise RuntimeError("Standalone SP2 registration failed")
if any(name.startswith(("arcade", "imgui_bundle", "modules.base", "src.client")) for name in sys.modules):
    raise RuntimeError("Headless registration loaded graphics or Base")
"""],
        cwd=root,
        env=env,
        check=True,
    )
