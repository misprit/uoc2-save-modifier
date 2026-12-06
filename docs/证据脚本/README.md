# 证据脚本

这些是写《开发规范与Prompt.md》时用来**取证**的脚本 —— 规范里每一条
"实测结论"都能用它们重新跑一遍复核。

## 怎么用

```powershell
# 终检：检查规范文档自身的结构（锚点、表格、编号连续性、坏字符）
python 证据脚本\v6_check.py
python 证据脚本\v11_verify.py

# 单个取证脚本，直接跑（大部分是 python <脚本名>）
python 证据脚本\e126_unicode.py
```

## 目录里有什么

| 前缀 | 内容 |
|---|---|
| `a*` `b*` `c*` `d*` | 早期普查：容器结构、字段集、状态分类、覆盖盲区 |
| `e*` | 逐条取证：字段/字节码/存档普查（§12 表格逐条对应） |
| `v6_check` / `v11_verify` | 规范文档自身的终检 |

## ⚠️ 两条注意事项

1. **脚本里有本机绝对路径**（游戏安装目录、`D:\MiniMax\_analysis` 等）。
   它们是"取证现场"，**故意没改** —— 改了就不再是当时的证据。
   在别的机器上跑要先改路径。
2. 部分脚本会**读玩家的真实存档**（只读），部分会写临时目录。
   都在 `%LOCALAPPDATA%\.uoc2\save` 下只读，不会改存档。

## ⛔ 只读守卫（2026-12-06 事故后新增，**必读**）

本项目曾因在**游戏安装目录**里构造游戏自己的
`SerializationDirectory(...)` 而**永久删除**了 `west.usc` 的内容：

* `SerializationDirectory.__init__(location, mode='w')` 默认 `'w'`
  ⇒ `remove_and_create(location, create=True)`
  ⇒ win32 分支 `os.renames(dir, dir+'_')` + `shutil.rmtree(dir_)` + `makedirs`
  ⇒ **旧内容永久删除（不过回收站），目录只剩空壳**；
* ⚠️ 实测：`__init__` **不保存 `mode`** ⇒ **事后查不出**它是不是写模式
  ⇒ 只能**构造时**强制。

### 三条硬规则

1. **游戏安装目录 = 只读源** —— 任何探针不得在其中创建/删除/改名；
   需要写 ⇒ **先复制到 `.scratch/` 或临时副本**。
2. **构造游戏的序列化对象必须显式 `mode='r'`** ⇒ 用
   `_guard.read_only_dir()` / `_guard.ReadOnlySerializationDir`。
3. **探针必须自证只读** ⇒ 用 `_guard.guard_readonly([...], fn)`
   （跑前跑后对目标目录做快照比对，不一致**立刻中止并报告**）。

### 守卫范围（2026-12-06 收窄，用户拍板）

原先守**整个**游戏安装目录，但这个目录是**兄弟 mod 项目的开发现场**：
实测有安装器在运行期间往 `lib/uoc2/state/game/` 写 `undo_*.pyc` /
`mod_bootstrap.pyc` / `preview_*.pyc`（`CreationTime` 落在我们的运行窗口内、
`LastWriteTime` 保留自 mod 构建时间）⇒ 守卫被**外部**改动触发，套件无辜变红。

⇒ **严格集合**（被改就失败）= 我们真正会碰、且碰坏就不可逆的东西：

* `_packages/*/data/campaigns` —— 战役数据（事故现场）；
* `lib/tools` —— `SerializationDirectory` 自己的代码；
* `lib/uoc2/state/{campaign,scenario,gamelike}` —— 我们 import 的战役代码。

其余（`lib/uoc2/state/game/**` 等 mod 领地）**只记录、不失败**。

⚠️ **守卫的判定口径**（2026-12-06 补强）：快照记录每个文件的
`(mtime, size)`，`diff_snapshots` **两者都比**。

* 起因：实测「刚建的文件立刻覆写」有 **188/200** 的概率落在同一个时钟 tick 内
  ⇒ mtime 不变 ⇒ 只比 mtime 的旧守卫**漏检**；
* 补强后：大小变化的同 tick 改写 **200/200 检出**；
* **剩余盲区**：**同长度**且同 tick 的改写仍可能漏检（实测 102/200）——
  只有内容哈希能抓，而游戏目录有 4.28 GB，哈希代价不可接受
  ⇒ 探针仍**不能**把「守卫没报」当成「绝对没写过」的证明；
* 守卫自测用例因此显式 `os.utime` 推后时间戳（保持确定性）；
* 单元测试：`tests/test_guard.py`（6 项，全部在临时目录里做）。

⚠️ **`[守卫提示]` 文案带目标目录**（2026-12-06 修）：自测用例
`TestReadOnlyGuardScope::test_mod_territory_change_does_not_fail` 在**临时目录**
里改 `undo_action.pyc` 来证明「mod 领地只提示不失败」，旧文案没写目标是哪个目录
⇒ 看起来像**真实游戏安装目录**被改了。取证：外部 50ms 轮询 1689 次
stat（mtime/ctime/size）零变化 + 文件 SHA256 不变 + 游戏目录 45 分钟内无任何
新 mtime ⇒ 游戏目录**没被碰**，是自测用例自己打印的。

### 怎么用

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, read_only_dir, snapshot

# 读游戏目录 ⇒ 整个主流程包在守卫里
def main():
    return guard_readonly([GAME_DIR], _main_inner)

def _main_inner():
    ser = read_only_dir(os.path.join(GAME_DIR, "lib"))   # 强制 mode='r'
    ...
```

`e171`–`e174`、`e176` 五个脚本**已全部接上守卫**；

### 近期脚本

| 脚本 | 证明什么 |
|---|---|
| `e171_branch_data.py` | 游戏包自带全部分支数据 |
| `e172_appearances_truth.py` | 历史线口径与游戏真值逐单位一致 |
| `e173_dup_maxst_and_faction.py` | 重复 `max_st` + 玩家阵营的权威来源 |
| `e174_vs_neighbor.py` | 与隔壁研究对照（58/58） |
| `e175_guard_selftest.py` | 只读守卫自检（5 项） |
| `e176_variant_three_files.py` | **变体名册三文件**与游戏真值对拍（108/108；只 `units.yml` 的旧口径 90/108 不一致） |
| `e177_front_plans_offering.py` | 分支「玩家到底能选哪些计划」—— `Campaign.get_front_plans` 逐点对拍（**2259 组、0 不一致**；数据层 0 不一致） |

`tests/test_appearances_real.py` 用类级 mixin `ReadOnlyGameDirMixin` 守护
（`addCleanup` ⇒ 即使用例 `skipTest` 也会比对）。

### 守卫自检

```powershell
python 证据脚本\_guard.py     # 需要先把游戏 lib 挂进 sys.path
```

自检覆盖：默认 mode 确实会清空目录（**只在临时目录里验证**）、
显式 `'r'` 不会删、守卫能发现删除、写模式对象事后查不出。

⚠️ **自检绝不碰游戏目录** —— 全部在 `tempfile.mkdtemp()` 里做。

## 与规范文档的对应关系

`../开发规范与Prompt.md` 的 **§12「证据与复现」** 表格逐条列出了每个脚本
负责证明哪一条结论；§10 的坑清单里带 `e1xx` 编号的条目也对应这里的脚本。
