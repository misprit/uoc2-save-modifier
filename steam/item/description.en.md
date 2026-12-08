Unity of Command 2 Save Editor
Version {version} | Standalone tool (not game content)

[b]Manual launch required[/b]
This is a [b]standalone tool[/b], not a game mod: subscribing only downloads one zip file. Nothing is installed into the game, and you do not need to copy anything into the game folder.
Subscribing does NOT mean it is installed: extract the zip file yourself, then run the exe inside it.

[b]What you can change[/b]
Campaign progress (prestige / score); units (experience, strength, movement / action points, fortification level, supply tier and supply source, specialist attachments and suppression, combat markers, display name); HQs (CP, whether the HQ already moved this turn, supply trucks, unit pool, skill branches and specialisations); cards and shop (price, stock, listing, free / priced, used flag); theater assets during a battle (air strikes, naval bombardment); turns during a battle (the turn limit and each objective's deadline, editable separately); and one-click repair of destroyed cities (the “Ruins”).

[b]New in this version: see how many more battles each unit will fight[/b]
The game only reports each unit's remaining appearances along the historical line, so players who took a branch cannot tell. The Campaign page of this tool now has a route map: click an end node and it works the whole route back; where the road forks, click to pick one. With a route chosen you get an appearances table: for every unit, how many battles it has already appeared in and how many are left; units that will not appear again after the current battle are marked in red (a good moment to strip their specialists and reclaim their strength). When a campaign has reached its end the whole front is drawn as well, with the segments already played shown in grey.
This part is read-only: the route only lasts while the page is open, nothing is written back to the save and campaign progress is never changed.

[b]How to use[/b]
① Exit the game first, or return to the main menu (if the game is running, it overwrites your changes with the in-memory save when it exits). ② Extract the downloaded archive anywhere, open the extracted folder and double-click 统一指挥2存档修改器.exe (it opens a window - that window IS the interface). ③ Pick a save, edit, click “Apply changes” in the top right, confirm, and it writes the file.

[b]Download location[/b]
steamapps/workshop/content/809230/3848469654/
Or in the Steam client: Workshop -> Subscribed -> this item -> Files.

[b]Language[/b]
The button in the upper-right corner of the save file selection page is the language change selector. Chinese and English are supported, and it can follow the language of the save file.

[b]Where your saves live[/b]
Your saves live in the game's own folder (%LOCALAPPDATA%\.uoc2\save), [b]not[/b] in this tool's folder, so Steam updates never touch them. This tool reads that folder directly by default.

[b]Requirements[/b]
Windows 10 / 11 (Edge ships with it, no extra browser needed) and the game folder (found automatically; if not, click “Specify game folder manually” and pick the game root, which should contain _packages or lib\uoc2).

[b]Undo[/b]
Every write takes a backup of the original save first, and you can undo in one click; backups can also be recycled from the overview page. They live in the bak/ folder of this tool.

[b]Antivirus notice[/b]
Security software may block the bundled python runtime (unsigned, run from a user-writable folder). The symptom is 「服务没能启动 / Service failed to start」. Fix: add the whole extracted folder to that antivirus' trust list (whitelist) and run again - no need to disable protection.

Author: 烟柳边城 misprit (unofficial tool, not affiliated with the game's developer)

Please report problems in this item's Steam comments (version, game language, steps to reproduce and screenshots are all helpful).
