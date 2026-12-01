统一指挥 2 存档修改器 / UoC2 Save Editor
Version 1.5.1 | Windows | 独立工具（非游戏内容）

需手动运行 / MANUAL LAUNCH REQUIRED
这是一个**独立工具**，不是游戏 mod：订阅只会下载一个压缩包，不会替你安装，也不需要往游戏目录里装任何东西。
It is a STANDALONE TOOL, not a game mod: subscribing only downloads one zip file. Nothing is installed into the game, and you do not need to copy anything into the game folder.
订阅 ≠ 已安装：下载完请自己把压缩包解压出来，再运行里面的 exe。
Subscribing does NOT mean it is installed: extract the zip file yourself, then run the exe inside it.

能改什么 / What you can change
战役进度（声望 / 分数）；单位（经验、战力、移动力 / 行动力、工事等级、补给档位与补给来源、特种兵挂载与压制、作战标记、显示名）；总部（CP、本回合是否已移动、补给卡车、兵库、技能分支与专精）；卡牌与商店（价格、库存、上下架、免费 / 收费、是否已使用）；战斗中的战区资产（空袭 / 炮舰轰炸次数等）；以及一键修复被摧毁的城市（「废墟」地块）。
Campaign progress (prestige / score); units (experience, strength, movement / action points, fortification level, supply tier and supply source, specialist attachments and suppression, combat markers, display name); HQs (CP, whether the HQ already moved this turn, supply trucks, unit pool, skill branches and specialisations); cards and shop (price, stock, listing, free / priced, used flag); theater assets during a battle (air strikes, naval bombardment); and one-click repair of destroyed cities (the “Ruins”).

怎么用 / How to use
① 先退出游戏或退到游戏主页面（游戏开着时它退出会用内存里的存档覆盖你的改动）；② 把下载到的压缩包解压到任意目录，进解压出来的文件夹，双击 `统一指挥2存档修改器.exe`（会开一个窗口，那就是界面）；③ 选存档 → 改 → 点右上角「应用更改」→ 二次确认后写盘。
Exit the game first (if it is running, it overwrites your changes with the in-memory save when it exits). Extract the downloaded archive anywhere, open the extracted folder and double-click `统一指挥2存档修改器.exe` (it opens a window - that window IS the interface). Pick a save, edit, click “Apply changes” in the top right, confirm, and it writes the file.

下载位置 / Download location
steamapps/workshop/content/809230/3848469654/
在 Steam 客户端里：创意工坊 → 已订阅 → 本项目 → 文件。
In the Steam client: Workshop -> Subscribed -> this item -> Files.

切换语言 / Switch to English
初始读档页面右上角按钮是切换语言选项。支持中英文和跟随存档语言。
The button on upper-right corner of the save file selection page is language change selector. Support Chi & Eng.

存档在哪 / Where your saves live
存档在游戏自己的目录里（`%LOCALAPPDATA%\.uoc2\save`），**不在**本工具的文件夹里 ⇒ Steam 更新不会弄丢你的存档。本工具默认直接读那一份。
Your saves live in the game's own folder (`%LOCALAPPDATA%\.uoc2\save`), NOT in this tool's folder, so Steam updates never touch them. This tool reads that folder directly by default.

需要什么 / Requirements
Windows 10 / 11（系统自带 Edge 即可，不需要另装浏览器）；游戏本体目录（启动页会自己找，找不到就点「手动指定游戏目录」，选到游戏根目录，里面应该有 `_packages` 或 `lib\uoc2`）。
Windows 10 / 11 (Edge ships with it; no extra browser needed) and the game folder (found automatically; if not, click “Specify game folder manually” and pick the game root, which should contain `_packages` or `lib\uoc2`).

改完可撤销 / Undo
写盘前自动备份原存档，改完一键撤销；备份也能在概览页批量回收。备份放在修改器目录的 `bak/` 里。
Every write takes a backup of the original save first, and you can undo in one click; backups can also be recycled from the overview page. They live in the `bak/` folder of this tool.

已知限制 / Known limitations
手牌里不能直接加空降 / 登陆卡（保守兜底，卡牌商店侧不受影响）；总部经验 / 经验目标不能手改（游戏按战役规模动态重算，想升级请改分支等级 / 技能专精）；
You cannot add airborne / landing cards directly to your hand (a conservative safeguard; the card shop is unaffected). HQ experience and experience targets cannot be edited by hand (the game recomputes them from campaign size). 

杀毒软件提示 / Antivirus notice
360 / 火绒 / 腾讯电脑管家等安全软件有时会拦截本工具自带的 python 运行时（未签名、从用户可写目录运行），表现为双击后报「服务没能启动」。解决办法：把解压出来的整个文件夹加进该杀毒软件的信任区（白名单），再重新运行 —— 不需要关闭防护。
Some antivirus software (360, Huorong, Tencent PC Manager, …) may block the bundled python runtime (unsigned, run from a user-writable folder). The symptom is 「服务没能启动 / Service failed to start」. Fix: add the whole extracted folder to that antivirus' trust list (whitelist) and run again — no need to disable protection.

作者：烟柳边城 misprit（非官方工具，与游戏开发商无关）
Author: 烟柳边城 misprit (unofficial tool, not affiliated with the game's developer)

有问题请直接在本项目的 Steam 评论里说（评论里附上版本号、游戏语言、复现步骤与截图更好）。
Please report problems in this item's Steam comments (version, game language, steps to reproduce and screenshots are all helpful).
