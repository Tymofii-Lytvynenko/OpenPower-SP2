# Manual Reference Capture Workflow (SuperPower 2 v1.5.7)

Because the Steam binary (`joshua.exe`) does not support headless scripted save capture, follow these minimal steps locally to capture reference saves for behavioral comparison:

1. Launch **SuperPower 2** from Steam (`C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2`).
2. Start a **Single Player** game with default settings (`Starting_Year = 2001`), select **United States (USA)**, and pause immediately on Day 0.
3. Save as `usa_day0` and verify `MODS\SP2\save\usa_day0.gss`. This is the [default starting world](../README.md#1-create-the-starting-world).
4. Unpause at Speed 1, advance **14 game days** (one SP2 budget iteration), pause, and save as `ref_usa_day14`.
5. Advance to **30 game days**, pause, and save as `ref_usa_day30`.
6. Keep all `.gss` and `.gsc` files outside Git repositories (blocked by `.gitignore` and `provenance.py`).
7. Inspect captured saves with `sp2_importer.save_importer.discover_sp2_saves()` and compare normalized tables using `sp2_importer.comparison.compare_tables()`.
