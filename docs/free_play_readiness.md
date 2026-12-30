# Free Play readiness

OpenPower-SP2 0.1.0 targets Windows single-player Free Play in English.
The [player guide](../README.md) covers installation, the required local
v7 server save and controls. See [Spec 07](spec/07_roadmap_and_reusability.md#current-status--active-roadmap)
for milestone decisions and [verification](capability_verification_matrix.md)
for the checks behind them.

## Supported flow

1. Start from the local 2001 day-zero world, choose an active country and
   decide whether the computer should run other countries. The default is off.
2. Begin paused. Manage the selected country, issue orders and advance time.
   The player retains authority over the selected country.
3. Save a checkpoint with F3. Return to setup with F10, select the checkpoint
   and load it. Confirm the country, clock, pause state and management choice.

The [control audit](free_play_control_audit.md) and [command audit](free_play_command_audit.md)
cover native interactions and server receipt. [Strategic Free Play](strategic_free_play.md)
and the [economic results](treasury_and_diplomacy.md) cover longer sessions.

## Limits

- Supply your own game data. Imported active saves can contain ongoing
  orders that the importer does not reconstruct fully. Use the day-zero
  start for a reproducible new game.
- Campaigns, scripted objectives and multiplayer are outside this release.
- Long sessions can be demanding. High-speed server steps have exceeded
  the [responsiveness target](capability_verification_matrix.md#high-speed-free-play-probe).
  One [five-year run](economic_growth.md#verification-and-reproduction) required
  a restart from a checkpoint after memory exhaustion. Save periodically.
- Continuation checks compare the module with itself. They do not establish
  full equivalence to the original game. See the [parity audit](port_parity_audit.md)
  and [open issues](technical_debt.md).

## Release candidate checks, 2026-12-30

A clean Windows install of Core `cf4a1ae` resolved only `sp2` from the
extracted 0.1.0 package. The package contained 222 files. All matched the
working sources byte for byte. The client registered without a local font.
The missing-save check reported the expected filename and override.

With the default local save, the paused Ukraine session had 194 active
countries. All 29 tables matched after a quick save and reload with foreign
management off. A separate client connected to the production server with
foreign management on, received the initial state and shut down cleanly.
These were programmatic checks. The window was not reviewed visually.

The standalone CI selection passed 127 tests on Windows with Python 3.14
in a source copy without the sibling engine. The hosted Linux job uses
Python 3.13 and was not run here. The [earlier long sessions](economic_growth.md#193-five-year-campaigns)
remain the campaign evidence.

The final static checks passed. Full verification passed 3,716 tests
and failed one. The N-01 headless timing test measured a mean of 175.27 ms
per game day against a target below 100 ms. An earlier full run measured
135.82 ms. The same test passed in isolation, including the deterministic
replay. The cause of the timing variation remains open. The command audit
reported no missing rejection or replay cases.

## Source checks on Windows

Use the sibling directory layout from the [player guide](../README.md#2-arrange-the-folders).
Run the first command in OpenPower-Core. The development extra includes
the verification tools.

```powershell
uv sync --locked --python 3.14 --extra dev
Set-Location ..\OpenPower-SP2
./quality.ps1 -Mode check-fast
./quality.ps1 -Mode check
./quality.ps1 -Mode verify
```

The [standalone CI job](../.github/workflows/ci.yml) lists the checks
that can run without either the engine or the game. Installed campaign
probes are separate and require local inputs. Use temporary profiles.
The installed Free Play runner always uses the default `usa_day0.gss`.

## Player distribution

The public engine revision is [0a48f8d](https://github.com/Tymofii-Lytvynenko/OpenPower-Core/tree/0a48f8d969f67cc10f02d8264235ccdab126cc5f).
The local pre-publication revision `cf4a1ae` above identifies the source
before import sorting, documentation cleanup and CI changes. The combined
ZIP includes this public engine beside the module. Each project keeps its
own directory. The engine license is in `OpenPower-Core/LICENSE.md`.

Export only the README, module and importer from the reviewed revision.
Keep OpenPower-Core separate. Build both ZIPs and their SHA-256 files from the exact reviewed commits
(Python 3.11+, Git, and the sibling Core checkout are required):

```powershell
python tools/package_player_release.py --core ../OpenPower-Core `
  --core-commit 0a48f8d969f67cc10f02d8264235ccdab126cc5f `
  --sp2-commit 8617e59cabc2b4c87649afb7349e613be0363bc1 `
  --output-dir ../player-release
```

The packager reads committed Git blobs, not working files, and rejects
unexpected or non-text payloads in its player source trees. It refuses
to overwrite existing release files. Update both full commit IDs for
each new reviewed release; a repeat build of the same inputs uses the
same layout and checksums in the same packaging environment.

Extract into an empty directory beside a clean copy of the engine and
repeat the supported flow. Exclude local fonts, imported data, SDK files,
profiles, development tools and diagnostic reports.

## Earlier reviews

The [historical readiness log](history/free_play_readiness.md) preserves
dated assessments, reproduction notes and earlier blockers. Consult the
linked milestone checks for subsequent changes.
