# AGENTS.md —— 《统一指挥 2》存档修改器

> **给 AI 协作者的工作指令**，不是产品文档。
> 产品与技术的事实源是 `docs/开发规范与Prompt.md`；这里只放**纪律、命令与环境事实**，不复述规范。

> ⚠️ **作用域守卫**：本文件对**开发会话**生效（工作目录在仓库根或 `src/` `tests/` `docs/` `tools/` 下）。
> 如果你的工作目录是 `.review/` ⇒ 你是**审阅者**，改读 `.review/AGENTS.md`（那份是只读审阅协议），
> 下面的要求不适用于你 —— 尤其：**不 commit、不 push、不改源码**。

## 0. 项目一句话

《统一指挥 2》(Unity of Command II) 的**存档修改器**：Web 界面（HTML/CSS + 本机 127.0.0.1 服务）
+ Python 核心库 `save_modifier_core`，自带 Python 运行时，解压即用，不联网。
平台：**Windows + Edge only**（用户拍板）。

## 1. 事实源（先读，再动手）

| 内容 | 文件 |
|---|---|
| 产品与技术的**唯一事实源** | `docs/开发规范与Prompt.md` |
| 工程上下文 / 进度 / 每次改动的来龙去脉 | `docs/开发上下文.md`（§7 工作方式；§5.1x 是逐次改动记录） |
| 发版清单与自检口径 | `docs/发布清单.md` |
| GUI 行为与交互规范 | `docs/GUI设计规范.md` |
| 核心库对外 API（签名被测试冻结） | `docs/核心库调用说明.md` |

## 2. 动手前的纪律

- **一改动一个 commit**；commit message 写清「症状 → 根因 → 改法 → 实测」。
- **改仓库文件一律用 Python 脚本**（脚本放 `.scratch/`），用 `rep(old, new, n)` 命中断言；
  写文件用 `io.open(..., encoding="utf-8", newline="")` ⇒ **无 BOM、LF、不 CRLF**
  （本仓库 `core.autocrlf=false` ⇒ git 不转换行尾，写进去是什么就是什么）。
- **临时产物只放 `.scratch/`**（已 gitignore，不进成品包）；**会话结束前清空**。
  同一用途的浏览器 profile / 隔离 appdata **固定一个目录反复用**
  （`tools/ui_audit.py` 用 `.scratch/ui_audit_profile`），要干净状态就**先删目录再跑** ——
  别每次新建带随机名的目录（实测教训：131 个 Edge profile = 4.16 GB）。
- **交付物一律进 git**，不要留在 `.scratch/`。

## 3. 改代码的硬性检查

- **i18n**：`L()` / `L2()` 里的中文字面量**必须**在 `src/save_modifier_web/web/i18n.json`；
  改 `L2` 模板 = 改 key ⇒ 词表要同步、**占位符名与顺序要一致**。
- **注释风格**：留＝游戏/系统硬约束、不变量、「为什么这样写」的依据（字节码证据指针、
  实测数据、会导致存档打不开的后果）；删＝历史叙述（「U94 之前…」「2026-11-20 审查…」）、
  决策汇报、复述代码、重复别处已有的约定。
- **只改注释的改动必须自证零行为变更**：剥离注释与 docstring 后比较代码 token 是否逐字符相同。
- **API 签名**：`docs/核心库调用说明.md` 的签名被 `tests/test_api_contract.py` 冻结 ⇒ 改签名要同步。

## 4. 命令

```powershell
# 全量测试（必须绿）
.\python\python.exe -m unittest discover -s tests -t .
# 单个测试文件
.\python\python.exe -m unittest discover -s tests -t . -p "test_x.py"
# i18n 词表审计
.\python\python.exe tools\i18n_audit.py
# 发版前自检（7 项）
.\python\python.exe tools\release_check.py --clean
```

⚠️ **测试挑存档一律用 `tests/_helpers.py` 的 `pick_save(内容判据)`**，
不要拿 `list_saves()[0]` —— 它按 **mtime 倒序**排 ⇒ 第一个 = 玩家**最近动过**的存档
⇒ 玩家一开新档，测试挑到的对象就换人 ⇒ 结果会莫名其妙地变红（2026-11-24 实例）。

⚠️ **条目编号按 `release_check.py` 的实际输出顺序**（2026-12-07 实测）：
① 仓库工作区干净 ② 成品 zip 完整 ③ **成品 zip 与当前代码逐字节一致** ④ 成品 zip 没漏打
⑤ 真实存档写回 + 撤销演练 ⑥ 随包测试在无游戏环境下不红 ⑦ 临时目录无残留。
⚠️ **第③项**在**发布之后 main 领先于 tag**（打包后又改了包内文档）时会红 —— 那是**预期状态**
（已发布的包与 tag 的树逐字节一致，可复现）⇒ **不要**为了消这个红项去动已发布的 tag 或重传资产。
⚠️ **第④项**在**打包后新增了应进包的文件**（如 `docs/发布说明-<版本>.md`）时也会红 —— 同样属预期。

## 5. 起服务与界面巡检

```powershell
# 起服务（隔离 appdata，别碰玩家真存档）
$env:UOC2_APPDATA = "$PWD\.scratch\appdata\.uoc2"
.\python\python.exe -u -m save_modifier_web.server --serve --no-window --no-browser
#   ⇒ 打印 [OK ] GUI 服务已启动：http://127.0.0.1:<端口>/?t=<token>（token 每次随机，URL 必须带 ?t=）

# 界面全盘巡检（要**系统 Python**，随包 python 没 pip、装不了 websocket-client）
#   第 3 个参数 = 要打开的存档 id（默认 "campaigns%2Fwest.usg"）
#   ⇒ 用隔离 appdata 时**必须显式传**，否则会去开一个不存在的存档 ⇒ 误报「存档不存在」
python tools\ui_audit.py http://127.0.0.1:<端口>/?t=<token> 9401 "campaigns%2F<存档名>.usg"
#   退出码 0 = 没有异常；1 = 有异常。
#   ⚠️ 工具**不过滤 favicon** ⇒ 界面干净时也会是「共 1 条异常(favicon.ico 404)」+ 退出码 1。
#   判据：**除 favicon 外没有别的异常** 就算通过（要看清单，别只看退出码）。
#   ⚠️ 存档要选**在战斗中**的：不在战斗中 ⇒ 回合页没有战斗目标表 ⇒
#      「回合页-状态列与重置按钮」会失败（与界面无关，别当回归查）。
#   ⚠️ **全新 profile 首次启动时 Edge 会另开首启标签页** ⇒ 修改器页面退到后台
#      ⇒ 后台标签页定时器被节流（1s 一次；隐藏 5 分钟后 1 分钟一次）⇒ 走查 / 截图
#      超时或卡住（实测走查整段超 600s、截图 30s 接收超时）。
#      工具已内置 `Page.bringToFront`；自己写探针时**也要先提到前台**。
#   ⚠️ **页面 hidden 时真鼠标事件整条被丢弃**（窗口被遮住/最小化 ⇒ `visibilityState=hidden`）
#      ⇒ `Input.dispatchMouseEvent` 的 mousedown/mouseup/click **到不了文档**，
#      而 JS 直调一切正常 ⇒ 「真点击」阶段**假红**（2026-12-07 实测）。
#      工具已内置 `Emulation.setFocusEmulationEnabled`；自己写探针时**也要开**。
#   ⚠️ **纯 API 探针必须自己发心跳** —— 服务靠**客户端心跳**判活
#      （`_watch_client` + `GRACE=60`）⇒ 没有任何页面心跳时 60 秒后 `httpd.shutdown()`，
#      之后的请求**卡住不返回**（socket 仍在监听、进程还在）⇒ 表现为探针超时。
#      探针里起个 daemon 线程每 5 秒打一次 `/api/ping`（不需要 token）。
```

## 6. 边界

- **不要自行打包 / 发版**：只有用户明确说「打包 / 出包」才跑 `tools/build_dist.py`；
  发布走 `tools/release_publish.py`（tag → release → 上传 → 双重校验一条命令）。
- **`.review/` 是只读审阅通道**：不提交、不清理、不改。
- **独立审阅报告要自己核验**：每条都用真实存档 / 真实代码 / 只读探针确认属实才改；
  不属实的要说明为什么不改。报告在 `.review/outbox/REVIEW-<commit>.md`，
  待裁决清单是 `.review/STATUS.md`。
- **真实存档不可写**：验证一律用副本（`tests/_fixtures.py` 的 `make_save`，
  或复制到 `.scratch/appdata/`）。玩家存档在 `%LOCALAPPDATA%\.uoc2\save`，**不要动**。

## 6b. ⛔ 游戏安装目录 = 只读源（2026-12-06 事故后）

> **本项目曾因违反本节而永久删除游戏数据。** 机制与证据见
> `docs/开发上下文.md` §5.1dd 与 `docs/回合数修改-可行性研究.md` §34。

- **游戏安装目录**（`D:\SteamLibrary\steamapps\common\Unity of Command 2`）
  是**只读源**：任何探针 / 脚本都**不得**在其中创建、删除、改名任何东西。
  需要写 ⇒ **先复制到 `.scratch/` 或临时副本**再操作。
- **构造游戏的序列化对象必须显式传 `mode='r'`**：
  `SerializationDirectory(location)` 默认 `mode='w'` ⇒
  `remove_and_create` ⇒ win32 下 `os.renames(dir, dir+'_')` + `shutil.rmtree`
  ⇒ **清空目录内容且不可逆**（目录只剩空壳）。
  ⚠️ 实测：`SerializationDirectory.__init__` **不保存 `mode`** ⇒
  **事后查不出**它是不是写模式 ⇒ 只能**构造时**强制。
  用 `docs/证据脚本/_guard.py` 的 `read_only_dir()` / `ReadOnlySerializationDir`。
- **调游戏 API 前先读它的实现**确认副作用 ——
  **名字像只读不等于只读**（`SerializationDirectory` 就不）。
- **探针必须自证只读**：跑前跑后对目标目录做**快照比对**
  （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
  用 `docs/证据脚本/_guard.py` 的 `guard_readonly([...], fn)`。
- **不可逆动作**（删除 / 覆盖 / 改外部系统）**先说后果、等人点头**。
  本项目删文件一律用 `rm -- "路径"` 走回收站，**且只允许工作区内的目标**。
- **发现自己造成破坏**：**立刻停止、立刻报告、给出恢复路径**，
  **不要继续推测他人**。
- **没取证不要指认别的会话/项目** —— 指认前必须有工具调用记录 / 文件时间戳 /
  进程证据；不足就只能写「疑似」并说明缺什么。

## 7. 本机环境事实（已实测，别再踩）

- **编码**：系统 **ACP=65001**（2026-11-23 开了「Beta: 使用 Unicode UTF-8 提供全球语言支持」
  并重启；**此前是 936/GBK** ⇒ 下面几条结论在改之前是**反过来**的）。
  当前会话的 shell 是 **pwsh 7.7.0**；**Windows PowerShell 5.1 仍在**
  （`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`）。
  实测（5.1）：裸 `Get-Content` 读 UTF-8 文件**已正常**（改 ACP 前乱码）；
  但 **`>` 重定向仍写 UTF-16LE**（首字节 FF FE）⇒ 仍要禁；
  `Set-Content`（默认）现在写 **UTF-8 无 BOM**（改 ACP 前是 GBK）。
  ⇒ **GBK 旧文件现在会被当 UTF-8 读成乱码**（乱码方向反了）——
  真 GBK 文件用 `[System.IO.File]::ReadAllText($p, [Text.Encoding]::GetEncoding(936))`。
  ⇒ 读文件优先用 `read`/`grep` 工具（Node UTF-8）；**写仓库文件一律走 Python 脚本**（§2），
  别依赖 cmdlet 的默认编码。
  ⚠️ **Python 的 `locale.getpreferredencoding()` 现在是 `cp65001`**（改 ACP 前 `cp936`）
  ⇒ `open()` 不带 `encoding=` 会按 UTF-8 走 ⇒ **所有文本读写必须显式写 `encoding="utf-8"`**
  （仓库现状已合规：`src/` `tools/` `docs/证据脚本/` 每一处都显式写了）。
- **代理**：全局 `git config --global http.proxy https.proxy http://127.0.0.1:7993`。
  ⚠️ **代理软件没开时，这个配置会让所有 git 远端操作失败**
  （实测报错 `Failed to connect to github.com:443 over proxy 127.0.0.1`）。
  ⇒ 代理没开时用**单次绕过**：`git -c http.proxy= -c https.proxy= push`（不动全局配置）；
  直连是否可用**每次先测**（`git -c http.proxy= -c https.proxy= ls-remote origin`）。
- **仓库路径含中文** ⇒ 脚本里写路径用 `os.path.join` / `Path`，别手拼反斜杠。
- **PowerShell**：5.1 里 `&&` / `||` 不可用；`Remove-Item` 被本地安全策略拒
  （删文件用 `rm -- "路径"` 走回收站，**只允许工作区内的目标**）。
- **写长 commit message**：PowerShell 里带转义引号会解析失败 ⇒ 写到文件再 `git commit -F`。

## 8. 每步开发后清干净（用户 2026-11-23 明确要求）

**入库内容的基线约 82 MB**（`python/` 26.6 + `lib/` 4.6 + 源码文档 ~6 + 当时的 `.git` 33.5）。
**2026-12-07 实测仓库总 170.4 MB** —— 多出来的都是**不入库**的本地数据：
`data/` 33.7（Edge profile / 日志 / 撤销记录）、`steam/build/` 20.9（Steam 载荷构建产物）、
`bak/` 18.9（存档备份）、`dist/` 10.0（当前版本成品包）；`.git` 也已涨到 46.2 MB（历史累积，正常）。
⇒ **判据看「入库内容有没有多出不该入库的东西」，不是看总大小。**

**每做完一组改动（跑完测试、提交完）就清一次**：

| 清什么 | 在哪 | 为什么能删 |
|---|---|---|
| 本轮的临时产物 | `.scratch/` 里除 `.gitkeep` 的一切 | 约定就是「中间文件全放这里、会话结束清空」 |
| 巡检的浏览器 profile | `.scratch/ui_audit_profile/` | Edge 缓存，**可再生**（下次巡检重建）。U172 的「固定目录」指**路径固定**，不是必须留着 |
| `bak/` 里 **sha256 重复**的备份 | `bak/*_BACKUP*.usg` | 测试现在把备份目录指向临时目录（`UOC2_BAK_DIR`）⇒ 不再往仓库堆；现存的是**玩家真存档的旧副本**（回滚点）⇒ **删前先比 sha256，且要用户点头** |
| 旧成品包 | `dist/` 里版本号**低于** `version.py` 的 zip | 已被取代；GitHub 上都有、且能从各自的 tag 复现。**保留当前版本那一份**（`release_check` 第②③④项要看它） |
| 仓库根的 `.usg` 副本 | 仓库根的 `*.usg` | 是玩家真存档的副本（真身在 `%LOCALAPPDATA%\.uoc2\save`） |

⚠️ **不要删**：

* `bak/` 里**名字像真存档**的（`west_BACKUP.usg` / `Stalingrad_BACKUP.usg` …）——
  那是玩家真存档的**唯一**旧副本（存档目录里**没有** `_BACKUP` 文件），
  且内容与当前存档**不同** ⇒ 是真实的回滚点。
* `.git/` `python/` `lib/` `src/` `tests/` `docs/` `tools/` —— **入库**的东西。
* `dist/` 里**当前版本**的 zip。

**删文件用 `rm -- "<路径>"`**（走回收站、可恢复）；**别用 `Remove-Item`**（被本地安全策略拒）。

## 9. 会话命名与交接（**实测坑，别再踩**）

- 本项目的会话标题格式：**`SM-S<阶段号> <主题>`**
  （短码 `SM` = 存档修改器；主题 4–12 字、**能被搜到**，不写「继续开发」这类空词）。
- **阶段号只增不减**：上一场是 `SM-S4` ⇒ 下一场是 `SM-S5`。
- ⚠️ **实测（2026-12-02 / 12-03 两次）**：**建会话时显式传 `title` ⇒ 标题按传入值生效**
  （12-03 交接 `SM-S6 v1.5.2发布后交接待命` 实测正常）；
  但 12-02 那场 `SM-S5` 曾被命名成 `SM-S1 v1.5.0发布后交接待命`
  ⇒ 「交接 ⇒ 标题被重置成 S1」这条**机制未复现**（12-03 没复现），
  **不要把它当成必然**；**也别依赖自动命名**：
  ⇒ 建会话时把 `title` 一次写对；若发现不对，事后 `session_update`（`session_id` 传 `me`）改名。
- 判据（仍然有用）：`session_get` 的 **`createdBySessionId` 指向上一场会话** ⇒ 说明它是上一场的延续，
  阶段号应当接着排（`SM-S<n+1>`），别另起编号。
- ⚠️ **这与侧栏的筛选 / 分组无关** —— 别往「看不见前面 S1–S3」那边找原因，
  那是另一回事（各项目（SM / TSQ / WYG / UNDO）各自独立递增：TSQ 已到 S8、WYG 到 S7）。
- 交接产物：`00_项目管理/项目交接单.md`（**分段追加**，不改写旧段）、
  `00_项目管理/下一对话启动提示词.md`（冷启动 prompt）。
