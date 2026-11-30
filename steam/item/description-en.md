**Standalone tool, not game content.** After subscribing, open the folder under *Steam → Workshop → Subscribed → this item → Files* and run `统一指挥2存档修改器.exe` inside it.

This is a **save editor** for *Unity of Command II*: it reads your save file, lets you change the numbers you care about (units, HQs, cards, store, campaign progress), and writes them back. **It does not touch the game files, does not modify the game itself, and does not corrupt the save format.**

---

## What you can change

* **Campaign progress** — prestige and score;
* **Units** — experience, strength, movement / action points, fortification level, supply tier and supply source, specialist attachments and suppression, combat markers, display name;
* **Headquarters** — CP, **whether the HQ already moved this turn**, supply trucks, unit pool, skill branches and specialisations;
* **Cards and shop** — price, stock, listing/removal, make free / priced, mark as used;
* **Theater assets during a battle** — air strikes, naval bombardment, etc.;
* **Repair destroyed cities** — the *Ruins* block on the campaign page restores ruined cities to full;
* **Undo** — every write takes a backup first, and you can undo in one click; backups can be recycled from the overview page;
* **mod-aware** — user packages in the game folder and mods in the Steam Workshop are read as well (specialist names, textures, campaign rosters…);
* Interface in **English / Chinese**.

## How to use (three steps)

1. **Close the game first** — if the game is running, it overwrites your changes with the in-memory save when it exits;
2. Find the folder in Steam and run `统一指挥2存档修改器.exe` (it opens a window — that window is the interface);
3. Pick a save → edit → click **Apply changes** in the top right → confirm → it writes the file.

> Saves live in the game's own folder (`%LOCALAPPDATA%\.uoc2\save`), **not** in this tool's folder ⇒ Steam updates never touch your saves.

## Requirements

* **Windows 10 / 11** (Edge ships with it; no extra browser needed);
* The game folder — the splash screen finds it automatically; if not, click *Specify game folder manually* and pick the game root (it should contain `_packages` or `lib\uoc2`).

## Known limitations

1. You **cannot add airborne / landing cards directly to your hand** (a conservative safeguard; the card shop is unaffected);
2. **HQ experience and experience targets cannot be edited by hand** — the game recomputes them from campaign size (edit branch level / skill specialisation instead);
3. **Scenario variants and skill-icon variants are not supported**;
4. Workshop mods are **not installed into the game automatically** (that is the game's own behaviour) — this tool *can read* their data, but whether the game uses them depends on the mod author's instructions.

## Backup download

All releases, outside Steam:
<https://github.com/misprit/uoc2-save-modifier/releases>

Issues: <https://github.com/misprit/uoc2-save-modifier/issues>

Author: **烟柳边城 misprit** (unofficial tool, not affiliated with the game's developer)
