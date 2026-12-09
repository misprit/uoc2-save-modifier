# Steam 创意工坊 —— 首次上传材料 + 后续更新流水线

> **本目录只管「材料与流水线」**；真正的上传动作在 Steamworks 后台做（见下面流程）。
> 原则同仓库其它地方：**素材与文案进 git（源资产）��可再生的东西不进 git（构建产物）。**

## 一、目录职责

```
steam/
├── README.md                 ← 本文件（唯一手册）
├── item/                     ← 源资产：文案（**进 git**）
│   ├── title.en.txt            item 标题（英文）
│   ├── title.zh-CN.txt         item 标题（简体中文）
│   ├── description.en.md       item 描述（英文，**BBCode** 格式）
│   ├── description.zh-CN.md    item 描述（简体中文，**BBCode** 格式）
│   ├── changelog.md            每次更新的变更说明（追加式）
│   └── item_id.txt             上传后回填 item 的 publishedfileid
├── art/                      ← 源资产：图（**进 git**，**每张 < 1 MB**）
│   ├── cover.png               主预览图 1920×1080（大中文标题 + 小英文标题 + 界面截图）
│   ├── thumbnail.png           item 缩略封面 512×512（风格参照兄弟 mod）
│   └── previews/*.png          7 张真界面截图
└── build/                    ← 构建产物：上传用的内容树（**gitignore**）
    └── v1.5.1/                 = dist 那个 zip 解开的样子 + steam-manifest.json
```

### 为什么这些**不**放在 `dist/` 里

| 东西 | 性质 | 放哪 | 理由 |
|---|---|---|---|
| 成品 zip | 构建产物 | `dist/`（已 gitignore，规矩是只留当前版本那一份） | 现有约定 |
| **Steam 提交文件** | 构建产物 | `steam/build/`（gitignore） | 由 dist 的 zip **生成**，不必再存一份 ⇒ 同一份内容两个地方 = 迟早不一致 |
| **Steam 表述**（标题 / 描述 / 变更说明） | 源资产 | `steam/item/`（进 git） | 要评审、要回滚、要能查"当初为什么这么写" |
| **封面与预览图** | 源资产 | `steam/art/`（进 git） | 同上；而且是**跟版本走**的素材，要能 diff |

## 二、两条命令（都在仓库根跑）

```bat
python tools\steam_build.py --visibility public --preview thumbnail
                                :: 生成 steam/build/v<版本>/（内容树 + 自检）+ workshop_item_<版本>.vdf
python tools\steam_shots.py     :: 重拍预览图 + 重拼封面/缩略封面（需要系统 Python + Pillow）
```

> ⚠️ **`--visibility` 每次都要显式写**：上传是**整份配置覆盖** ——
> 对已公开的物品写 `private`（=2）会**把它改回私有**。
> 已公开的物品 ⇒ 永远写 `--visibility public`。

**产出的 `workshop_item_<版本>.vdf` 就是「Steam 提交文件」** —— 格式照兄弟 mod 已验证的那份
（同一个游戏、同一个创意工坊）：`appid / publishedfileid / contentfolder / previewfile /
visibility / title / description / changenote`。标题、描述、更新说明都从 `steam/item/` 自动填好，
**不用手抄**。

⚠️ **VDF 里放哪一份文案 ⇒ `--lang` 决定**（默认 `en`）：
`--lang zh-CN` ⇒ VDF 里是中文那份。**但 SteamCMD 只会写 english 槽**
（见第四节之二之二）⇒ 想让中文玩家看到中文，**必须在客户端/网页里另外填中文槽**。

`steam_build.py` 会自检：版本号一致、必需文件齐全（启动器 exe / python / 界面 / 词表…）、
并生成 `steam-manifest.json`（文件数 / 总字节 / 每个文件的 sha256）。
**坏包进不了 `steam/build/`**（先解到临时目录、自检过了才落位）。

## 二之二、在 Steam 客户端里手动改这个 item（编辑入口在哪）

> **编辑入口在 Steam 客户端里，不在社区网页上。**
> `steamcommunity.com/sharedfiles/filedetails/?id=3848469654` 这个页面
> **匿名看不到任何编辑按钮** —— 那是**游戏开发商**（app 809230 的所有者）
> 在 `partner.steamgames.com` 后台才有的东西；我们发的是**普通条目（Community）**，
> 作者编辑入口在客户端。

### 路径

1. 打开 **Steam 客户端** → 顶部选 **「创意工坊」**；
2. 在创意工坊页面上切到 **「我的创意工坊内容」**（My Workshop Content）／「已上传」；
3. 找到 **「统一指挥 2 存档修改器 | Unity of Command 2 Save Editor (Standalone Tool)」**；
4. **右键它 → 「编辑…」** ⇒ 弹出编辑窗口（标题 / 描述 / 预览图 / 附加预览图 / 可见性…）。

### 能改什么、不能改什么

| 想做的事 | 在哪做 | 说明 |
|---|---|---|
| **附加预览图**（那 7 张界面截图 + 宣传图） | ✅ **客户端编辑窗口** | SteamCMD **传不了**（VDF 里没有这个字段）⇒ 必须手动 |
| 标题 / 描述 / 更新说明 | ✅ 客户端**或** SteamCMD | 两边都能改，**但会互相覆盖**（见下） |
| 主预览图（item 封面） | ✅ 客户端**或** SteamCMD | SteamCMD 侧：`tools/steam_build.py --preview thumbnail\|cover` |
| 内容（那个压缩包） | ✅ SteamCMD | 客户端不能替换载荷 |
| 可见性（公开 / 私有 / 未列出） | ✅ 客户端**或** SteamCMD | ⚠️ 同上，会互相覆盖 |

### ⚠️ 客户端与 SteamCMD **不要混用改同一项**

上传是**整份配置覆盖**：SteamCMD 每次传上去都会把 VDF 里的
`title / description / changenote / visibility / previewfile` **一并写过去**。
⇒ 你在客户端里改了标题或可见性，**下一次我用 SteamCMD 传内容时会被覆盖回去**。

**建议二选一**：
* **只用 SteamCMD（我们这边）** —— 标题/描述/封面/可见性都我改，你只负责附加预览图；
* **只用客户端** —— 那我不再对这条 item 做 SteamCMD 上传（内容更新也请在客户端做，
  但客户端不能替换载荷，载荷更新只能走 SteamCMD ⇒ 实际还是要混用，
  那就按"载荷一律走 SteamCMD，其余走客户端"分工，并告诉我客户端改了什么）。

### ⭐ 多语言标题 / 简介（2026-12-03 实测）

**Steam 创意工坊的标题与描述是按语言分槽存放的** —— 玩家看到哪一份，取决于他 Steam 客户端的语言。

依据：

* **官方 API**：`ISteamUGC::SetItemUpdateLanguage( handle, pchLanguage )` ——
  *"Sets the language of the title and description that will be set in this item update …
  If this is not set then \"english\" is assumed."*
  （`SetItemDescription` 的说明里同样写着 *"You can set what language this is for by
  using SetItemUpdateLanguage"*）；
* **社区作者也能用**：实测普通社区物品 `3596857088` 在 `l=english` 与 `l=schinese` 下
  返回**不同的标题和描述** ⇒ 不是开发者专属功能；
* **入口**：Steam 社区网页 `https://steamcommunity.com/sharedfiles/itemedittext?id=<物品ID>`
  （**匿名访问会被 302 到物品页** ⇒ 要登录 + 是作者）。

| 谁来写 | 能写哪些语言 | 怎么写 |
|---|---|---|
| **SteamCMD（我们这边的流水线）** | **只有 english 一个槽** | `workshop_item_<版本>.vdf` 的 `title` / `description` —— VDF **没有语言字段**（官方键只有 appid / publishedfileid / contentfolder / previewfile / visibility / title / description / changenote） |
| **Steam 客户端 / 社区网页编辑窗口** | **逐语言**（每个语言槽一个下拉） | 客户端：创意工坊 → 我的创意工坊内容 → 右键 →「编辑…」；网页：`sharedfiles/itemedittext?id=<物品ID>` |

⇒ **分工**：**载荷（那个 zip）走 SteamCMD**；**文案按语言在客户端/网页里逐语言填**。
仓库侧对应 `steam/item/` 下的**分语言源文件**（`title.en.txt` / `title.zh-CN.txt` /
`description.en.md` / `description.zh-CN.md`）—— 填的时候直接照着对应那份复制。

#### 📌 常规规矩（作者 2026-12-03 定，长期有效）

**多语言的标题与简介由作者本人在 Steam 客户端里手工填**，各语言槽各填一份。

AI 这边的职责**只有三件**：

1. 在仓库里维护**分语言源文件**（`steam/item/` 下按语言各一份）—— 内容、措辞、
   BBCode 格式、版本号占位符都对；
2. 把「可直接粘贴」的成品准备好（占位符替换成实际版本号）交给作者；
3. 填完后**复核线上三个语言页**（`&l=english` / `&l=schinese` / `&l=german`），
   并把线上版本**同步回仓库源文件**（以线上为准，作者可能微调过）。

**AI 不做的事**：**不代填线上槽位**（写线上物品 = 对外动作，须作者当轮明确指令），
不替作者决定措辞。

✅ **2026-12-03 已实施**：作者在 Steam 客户端里手工填好了**中英文两套**标题与简介，
线上复核通过（`l=english` 显示英文、`l=schinese` 显示中文、`l=german` 回落英文），
**BBCode 渲染正常**（`<b>` 生效，无字面 `**`），
**路径里的单反斜杠也正常**（`%LOCALAPPDATA%\.uoc2\save`）。
⇒ 仓库源文件已按「**线上为准**」同步回来。

⚠️ **分语言的两条内容约定**（作者 2026-12-03 拍板，有护栏守着）：

1. **英文槽不列国产杀软名**（360 / 火绒 / 腾讯电脑管家）—— 英文玩家不用这些，
   列出来只会让人困惑 ⇒ 英文版只写泛化表述（"Security software may block …"），
   **具体名字留在中文版**（中文玩家确实会碰到）。
   护栏：`tests/test_steam_av_wording.py`；
2. **别把「已知限制」段整段删掉** —— 那是真实限制（手牌不能加空降/登陆卡、
   总部经验不可手改），英文版目前**有意省略**了，但泛化的杀毒提示**必须留着**
   （那是玩家真会撞上的问题）。

⚠️ **两条已知的坑（都实测过）**

1. **描述走 BBCode，不吃 Markdown** ⇒ `**加粗**` 会**原样显示星号**（线上现状就是如此）
   ⇒ 文案里一律写 `[b]加粗[/b]`；
2. **VDF 里不能有 ASCII 直双引号** ⇒ KeyValues 解析器会把它当字符串结束 ⇒
   **描述被静默截断**（实测 1198 / 3780 字符）⇒ 文案里用中文弯引号 “ ”。

⚠️ **顺序风险（未实测）**：SteamCMD 上传是**整份配置覆盖** ⇒ 它会不会把**别的语言槽**也清掉，
**没有实测过**。⇒ 稳妥做法：**先在客户端把各语言槽填好，再跑 SteamCMD 传载荷**，
传完**回到物品页用不同 `&l=` 参数复核**（`l=english` / `l=schinese` / `l=german` 各看一次）。

### 手工上传（第一次建物品）怎么做

现在这条 item 已经建好了，**不需要再手工建**。
若将来要**新建**另一条 item：Steam 客户端 → 创意工坊 → 「创意工坊上传…」/
上传新内容 → 选 `Community（普通）` 类型 → 填标题/描述 → 选预览图 →
可见性选**私有** → 上传；成功后物品 ID 会出现在 item 页面 URL 里
（`?id=<数字>`）⇒ 把它填进 `steam/item/item_id.txt`。
⚠️ 建物品这一步也可用 SteamCMD（`publishedfileid=0`），但**绝对不要**用 0 去更新
已存在的物品（会造出重复物品，且 SteamCMD 删不掉）。

## 三、首次上传（一次性）

### 第 0 步：Steam 侧的前置条件（**得先确认，见第五节**）

1. 这个游戏的创意工坊**要有能放「工具/软件」的分类**；
2. 上传者要有 **Steamworks 账号**；
3. 准备好对应语言的描述与图。

### 第 1 步：备好材料（本仓库内完成）

```bat
python tools\steam_build.py        :: ⇒ steam/build/v1.5.1/
python tools\steam_shots.py        :: ⇒ steam/art/cover.png + previews/*.png
```

### 第 2 步：在 Steamworks 后台建 item

* 标题 → `steam/item/title.<语言>.txt`（**每个语言一份**）；
* 描述 → `steam/item/description.<语言>.md`（**每个语言一份**，**BBCode** 格式）；
* 更新说明 → `steam/item/changelog.md` 的最新一段（`steam_build.py` 已填进 VDF）；
* 内容目录 → `steam/build/v1.5.1/`（**里面只有那一个修改器压缩包**）；
* **主预览图（item 封面）= `steam/art/thumbnail.png`（512×512 方形）** ——
  VDF 的 `previewfile` 字段，**SteamCMD 自动传，不用手动**；
  想换成 1920×1080 那张：`tools/steam_build.py --preview cover`。

### ⚠️ 哪些要手动传（SteamCMD 管不了）

**额外预览图（Additional Preview Images）** —— VDF 里**没有**这个字段，
只能到 **Steamworks 网页后台**（Item Details → Additional Preview Images）手动上传：

| 图 | 文件 | 大小 |
|---|---|---|
| 宣传图（带中英标题） | `steam/art/cover.png` | 137 KB |
| 概览页 | `steam/art/previews/01-overview.png` | 93 KB |
| 单位页 | `steam/art/previews/02-units.png` | 247 KB |
| 总部页 | `steam/art/previews/03-hqs.png` | 158 KB |
| 卡牌页 | `steam/art/previews/04-cards.png` | 115 KB |
| 商店页 | `steam/art/previews/05-store.png` | 64 KB |
| 战区资产页 | `steam/art/previews/06-theater.png` | 182 KB |
| 战役页 | `steam/art/previews/07-campaign.png` | 118 KB |

⚠️ **每张都 < 1 MB**（Steam 的硬限制，超限 ⇒ 内容已入库但整次上传报错）。

### 第 3 步：上传后自检

* 订阅一次（用自己的号），确认：
  * Steam 把内容放到了 `steamapps\workshop\content\809230\<itemid>\`；
  * 在那个目录里双击 `统一指挥2存档修改器.exe` 能起来（**先退出游戏**）；
  * 存档目录 `%LOCALAPPDATA%\.uoc2\save` **没被动**（存档不在创意工坊文件夹里）；
* 界面截图与实际界面对得上。

### 第 4 步：回填

* `steam/item/changelog.md` 追加本次变更；
* `docs/发布清单.md` 记一条（item id、地址、订阅人数）。

## 四、后续更新（每次发版）

```bat
.\python\python.exe tools\build_dist.py     :: ① 先照常打包（现有流程）
.\python\python.exe tools\release_check.py --clean
python tools\steam_build.py                 :: ② 生成新的 steam/build/v<新版本>/ + workshop_item_<版本>.vdf
python tools\steam_shots.py                 :: ③ 界面变了才重拍（文案改了也要重拍封面）
```

然后在 Steamworks 后台：**更新 item → 重新上传内容树 → 填更新说明**
（更新说明取 `steam/item/changelog.md` 的最新一段），
最后回填 `docs/发布清单.md` 并提交。

> Steam 按**文件 diff** 同步 ⇒ 只改几个文件时，订阅端下载量很小。

## 五、⚠️ 前置条件与当前的障碍（**2026-11-30 实测**）

| # | 事项 | 状态 | 依据 |
|---|---|---|---|
| 1 | UoC2 创意工坊有「工具 / 软件」分类吗 | ❌ **没有** | 实测该游戏创意工坊现有 **136 个条目，`file_type` 全为 0**（普通社区条目），标签只有 `scenario` / `map` / `mod` ⇒ 没有 Programs/Tools 分类 |
| 2 | 上传者要什么资质 | ❓ | Steam 的工具类走 **Steamworks 账号 + Steam Direct 费用（官方文档：$100/应用）**；普通创意工坊条目则是**买了游戏就能发** |
| 3 | 分类 / 标签怎么选 | ❓ 取决于第 1 条 | 若只能用普通条目，本项目在社区眼里就"是个 mod"，与它实际是独立软件不符 |

⇒ **第 1 条不是我们能自己决定的**（那是游戏开发商在 Steamworks 里开的开关）。
在它开放之前，有三条路：

| 方案 | 做法 | 代价 |
|---|---|---|
| **A（最省事）** | 维持现状：GitHub Release + 手动分发压缩包 | 没有 Steam 的一键订阅更新 |
| **B** | 创意工坊里发一个**普通条目**，内容里放 exe + 说明，玩家订阅后自己去文件夹运行 | 社区会当成 mod；Steam 更新能按 diff 同步；**描述里写清"这是独立工具，不是游戏内容"** |
| **C** | 联系游戏开发商，请他们开创意工坊的「工具」分类 | 不可控；但一旦开了就是最正规的形态 |

⇒ **2026-11-30 用户拍板走 B**（与兄弟 mod 同样的做法：在 mod 自己的介绍页里写清用法即可）。
描述已按 B 路线改写：开头就是「需手动运行 / MANUAL LAUNCH REQUIRED」+
「订阅只下载文件，不会替你安装」+ 下载位置 + 三步用法。

⚠️ **别把"能上传"和"上传后会被当成游戏 mod"混为一谈**：
UoC2 的游戏本体**不读**创意工坊包（`paths.pyc::init_packages(mod_packages=())` 实证）
⇒ 我们把 exe 放那儿**不影响游戏本体**；但反过来，玩家也**不会**在游戏里"看到"这个订阅。

## 六、自检清单（上传前逐条过）

- [ ] `python tools\steam_build.py` 成功，且 `steam/build/v<版本>/` 里的 exe 能双击启动；
- [ ] `steam/art/cover.png`、`thumbnail.png` 与 `previews/*.png` 是**当前界面**的（界面改过就重拍）；
- [ ] **每张图都 < 1 MB**（Steam 会拒超限的图；脚本已自动压过，替换图后自己再确认一遍）；
- [ ] 描述用的是 `steam/item/description.<语言>.md`（**按语言各一份**，BBCode 格式）；
- [ ] **各语言槽都填过了**（客户端/网页里逐语言过一遍）⇒ 用 `&l=english` / `&l=schinese`
      各访问一次物品页复核标题与描述都对了；
- [ ] 描述里**没有 ASCII 直双引号**、**没有 Markdown `**` 粗体**（`tests/test_steam_multilang.py` 守着）；
- [ ] 描述里的下载链接指向 **GitHub Releases**（备用渠道，Steam 万一有问题还能拿到）；
- [ ] `steam/item/changelog.md` 追加了本次变更（**更新说明也只能进 english 槽** —— 走 SteamCMD）；
- [ ] 上传后订阅实测过（能启动、能改、存档没被动）；
- [ ] `docs/发布清单.md` 回填了 item id 与地址。

## 七、实测知识（2026-12-07，v1.7.0 两次上传核对）

### 1. SteamCMD 上传**只写 english 槽**，已手填的中文槽**不会被覆盖**

`workshop_build_item` 走的是 VDF（**没有语言字段**）⇒ 只更新 english 槽。
v1.7.0 两次上传（载荷 + 封面）之后复核：`l=schinese` 的中文简介**完好无损**，
`l=german` 仍回落英文。⇒ **中文槽只在客户端/网页里手填，SteamCMD 不会破坏它**
（与第二节「客户端与 SteamCMD 不要混用改同一项」不冲突：那条讲的是**同一语言槽**）。

### 2. 只换封面时 `time_updated` **不变**

v1.7.0 第二次上传只换了 `thumbnail.png`：官方 API 里 `time_updated` 与上传前**完全相同**，
但 `preview_url` 换了新哈希。⇒ **判断「线上图换没换」不能看 `time_updated`**，
要看 `preview_url` 是否变化，并把线上那张图**下载下来比字节数 / 目视版本号**。

### 3. 查线上状态：官方 API 最可靠

* `POST https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/`
  （匿名可用，body 里 `itemcount=1` + `publishedfileids[0]=<id>`）⇒ 直接给
  `visibility` / `file_size` / `title` / `description` / `views` / `subscriptions` / `preview_url`。
* 抓 `steamcommunity.com/sharedfiles/filedetails/?id=…` 页面**会误报**：匿名或数据中心 IP
  会被判成「该物品已被标记为隐藏」，与真实可见性无关。
* 本机实测：PowerShell `Invoke-WebRequest`（带浏览器 UA）正常，**`curl` / `curl.exe` 超时（退出码 28）**。

### 4. 只重做封面：不必重拍 7 张截图

`tools/steam_shots.py` 的 `make_thumbnail()` 单独可调（版本号读 `src/save_modifier_web/version.py`）：
系统 Python + Pillow，`importlib` 加载该模块后调用即可 ⇒ 只改版本号时**不用**重拍
`previews/*.png`（那 7 张要真界面，重拍成本高）。
⚠️ 2026-12-07 现状：`previews/*.png` 与 `cover.png` 仍是 2026-11-30 的旧图，
**与 v1.7.0 界面不符**（作者决定暂不重拍）⇒ 界面再变时一并重拍。
