统一指挥 2 存档修改器 / Unity of Command 2 Save Editor
Version 1.5.1 | Windows | 独立工具（非游戏内容）

需手动运行 / MANUAL LAUNCH REQUIRED
这是一个**独立工具**，不是游戏 mod：订阅只下载文件，不会替你安装，也不需要往游戏目录里装任何东西。
It is a STANDALONE TOOL, not a game mod: subscribing only downloads the files. Nothing is installed into the game, and you do not need to copy anything into the game folder.
订阅 ≠ 已安装：下载完请自己找到文件夹并运行里面的 exe。
Subscribing does NOT mean it is installed: open the folder yourself and run the exe inside it.

能改什么 / What you can change
战役进度（声望 / 分数）；单位（经验、战力、移动力 / 行动力、工事等级、补给档位与补给来源、特种兵挂载与压制、作战标记、显示名）；总部（CP、本回合是否已移动、补给卡车、兵库、技能分支与专精）；卡牌与商店（价格、库存、上下架、免费 / 收费、是否已使用）；战斗中的战区资产（空袭 / 炮舰轰炸次数等）；以及一键修复被摧毁的城市（战役页「废墟」块）。
Campaign progress (prestige / score); units (experience, strength, movement / action points, fortification level, supply tier and supply source, specialist attachments and suppression, combat markers, display name); HQs (CP, whether the HQ already moved this turn, supply trucks, unit pool, skill branches and specialisations); cards and shop (price, stock, listing, free / priced, used flag); theater assets during a battle (air strikes, naval bombardment); and one-click repair of destroyed cities (the "Ruins" block on the campaign page).

怎么用 / How to use
① 先退出游戏（游戏开着时它退出会用内存里的存档覆盖你的改动）；② 在下载目录里双击 `统一指挥2存档修改器.exe`（会开一个窗口，那就是界面）；③ 选存档 → 改 → 点右上角「应用更改」→ 二次确认后写盘。
Exit the game first (if it is running, it overwrites your changes with the in-memory save when it exits). Double-click `统一指挥2存档修改器.exe` in the download folder (it opens a window - that window IS the interface). Pick a save, edit, click "Apply changes" in the top right, confirm, and it writes the file.

下载位置 / Download location
steamapps/workshop/content/809230/ITEM_ID/
在 Steam 客户端里：创意工坊 → 已订阅 → 本项目 → 文件。
In the Steam client: Workshop -> Subscribed -> this item -> Files.

存档在哪 / Where your saves live
存档在游戏自己的目录里（`%LOCALAPPDATA%\.uoc2\save`），**不在**本工具的文件夹里 ⇒ Steam 更新不会弄丢你的存档。本工具默认直接读那一份。
Your saves live in the game's own folder (`%LOCALAPPDATA%\.uoc2\save`), NOT in this tool's folder, so Steam updates never touch them. This tool reads that folder directly by default.

需要什么 / Requirements
Windows 10 / 11（系统自带 Edge 即可，不需要另装浏览器）；游戏本体目录（启动页会自己找，找不到就点「手动指定游戏目录」，选到游戏根目录，里面应该有 `_packages` 或 `lib\uoc2`）。
Windows 10 / 11 (Edge ships with it; no extra browser needed) and the game folder (found automatically; if not, click "Specify game folder manually" and pick the game root, which should contain `_packages` or `lib\uoc2`).

改完可撤销 / Undo
写盘前自动备份原存档，改完一键撤销；备份也能在概览页批量回收。备份放在修改器目录的 `bak/` 里。
Every write takes a backup of the original save first, and you can undo in one click; backups can also be recycled from the overview page. They live in the `bak/` folder of this tool.

已知限制 / Known limitations
手牌里不能直接加空降 / 登陆卡（保守兜底，卡牌商店侧不受影响）；总部经验 / 经验目标不能手改（游戏按战役规模动态重算，想升级请改分支等级 / 技能专精）；场景变体 / 技能图标变体不支持；创意工坊里的 mod 不会自动装进游戏（这是游戏本身的行为），本工具能直接读它们的数据，但游戏能不能用要看 mod 作者的说明。
You cannot add airborne / landing cards directly to your hand (a conservative safeguard; the card shop is unaffected). HQ experience and experience targets cannot be edited by hand (the game recomputes them from campaign size). Scenario variants and skill-icon variants are not supported. Workshop mods are not installed into the game automatically (that is the game's own behaviour); this tool can read their data, but whether the game uses them depends on the mod author's instructions.

备用下载 / Backup download
全部历史版本与 Steam 之外的下载：https://github.com/misprit/uoc2-save-modifier/releases
问题反馈：https://github.com/misprit/uoc2-save-modifier/issues
All releases, outside Steam: https://github.com/misprit/uoc2-save-modifier/releases
Issues: https://github.com/misprit/uoc2-save-modifier/issues

作者：烟柳边城 misprit（非官方工具，与游戏开发商无关）
Author: 烟柳边城 misprit (unofficial tool, not affiliated with the game's developer)
