# OpenPower-SP2

OpenPower-SP2 0.1.0 is an independent single-player Free Play module for
OpenPower. Choose a country, run its economy and government, negotiate
treaties and direct its forces. Other governments can be controlled by AI.
This release targets Windows and the English interface.

## Before you start

You need all three components.

- **[OpenPower-Core](https://github.com/Tymofii-Lytvynenko/OpenPower-Core/tree/0a48f8d969f67cc10f02d8264235ccdab126cc5f)**, including its checked-in `uv.lock`, `mods.json` and
  `main.py`. The matching public engine revision is `0a48f8d`.
- **OpenPower-SP2**, from the player ZIP or this source repository.
- **Your own SuperPower 2 installation** with the original SP2 data and a
  local v7 server save. The tested version is Steam 1.5.7. The database
  importer uses the game's `fbclient.dll` and 32-bit Windows PowerShell.

The module includes no original game data, SDK source, saves or engine
binaries. Keep imported data and original files out of Git. Use the same
local game installation when continuing a session.

### 1. Create the starting world

In the original SuperPower 2 game, start a default 2001 single-player game
as the United States, pause immediately and save as `usa_day0`. Check that
`MODS\SP2\save\usa_day0.gss` exists under the installation directory. The
server save supplies the world. You can select a different country in
OpenPower. The companion `.gsc` file cannot replace the `.gss`.

### 2. Arrange the folders

From the [v0.1.0 release](https://github.com/Tymofii-Lytvynenko/OpenPower-SP2/releases/tag/v0.1.0),
extract `OpenPower-Free-Play-0.1.0.zip` into an empty folder to get both
projects. If you already have the matching engine, extract only
`OpenPower-SP2-0.1.0.zip` beside it. The engine resolves the module
relative to its own root.

```text
OpenPower-Core/
  main.py
  mods.json
  uv.lock
OpenPower-SP2/
  modules/sp2/mod.toml
  sp2_importer/fb15_extract.ps1
```

The engine's `mods.json` should list `../OpenPower-SP2/modules` in
`module_dirs` and `sp2` as the only entry in `active_mods`.

### 3. Start Free Play

Install [uv](https://docs.astral.sh/uv/) and open PowerShell in
`OpenPower-Core`. Set up the environment once, then use the second
command for subsequent launches.

```powershell
uv sync --locked --python 3.14 --no-dev
& .\.venv\Scripts\python.exe .\main.py
```

The default Steam locations are detected automatically. For a custom
library or a different starting save, set the relevant variables in the
same PowerShell session **before** launching the game. Substitute your paths.

```powershell
$env:OPENPOWER_SP2_INSTALL_DIR = 'D:\SteamLibrary\steamapps\common\SuperPower 2'
$env:OPENPOWER_SP2_SAVE = 'D:\My saves\my_start.gss'
```

## Playing

Use **Find country** to search by name or code, for example `UKR`. Select a
country, optionally switch **AI for other countries** off, then **Start Free Play**.
The world starts paused. Click the hourglass, choose a speed and select
**Resume**. Free Play has no scripted goals or deadlines.

Press F3 to save a quick checkpoint and F10 to return to setup.
Select the checkpoint and choose **Load Checkpoint** to resume on pause.
OpenPower stores the quick checkpoint under
`%LOCALAPPDATA%\OpenPower\sp2\saves\quick` by default. Keep original
SuperPower 2 saves separate from OpenPower checkpoints.

Right-drag to rotate the globe. Right-click a territory or group for its
menu. Use the wheel to zoom or hold Alt and draw a box with the left button.
To select several of your groups, drag a box around their flags. Shift adds
to the selection and Ctrl toggles it. Drag a selected flag onto a region
to move the group set. Press the right button before releasing to cancel.
Entering neutral territory can start a war and requires confirmation.
F1 opens the controls and guided tours.

### Play with computer-controlled countries

**AI for other countries** defaults to **ON** in a new game. Switch it
**OFF** before starting for manual play. To change this in a running session, pause with the hourglass,
open the hourglass again and choose **Enable AI for other countries** or
**Stop AI for other countries**. This leaves your advisers unchanged.
**Settings → Profile → AI aggressiveness** changes how the AI acts.
Loading a checkpoint restores its own country and management mode.

For scripted launches the environment variable below sets the initial
choice for new games (`0` for manual play; `1` for AI). An explicit selection
in the client takes precedence.

```powershell
$previous = $env:OPENPOWER_SP2_FOREIGN_MANAGEMENT
try {
    $env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = '0'
    & .\.venv\Scripts\python.exe main.py
} finally {
    $env:OPENPOWER_SP2_FOREIGN_MANAGEMENT = $previous
}
```

## Scope and source

This first release focuses on Free Play. Campaigns and multiplayer are
outside its scope. Import support for ongoing orders varies by save.
Economic results can diverge from the original game, particularly after
wars and changes in regional control.

The development repository includes setup checks, test instructions and
limitations in `docs/free_play_readiness.md`. The player ZIP omits the
developer tools, test suites and historical reports.
