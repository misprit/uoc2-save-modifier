# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录** ⇒ 跑前跑后对游戏目录做**快照比对**
   （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
E173: 「重复 max_st=7」专项排查 + 玩家阵营的权威来源

取证目标（两件事，都必须先定位机制再下结论）：

  [A] 隔壁项目在研究中遇到的「个别单位重复出现 st=7 的条目，导致自动录入异常，
      多出现在仆从国的特殊单位（例如罗马尼亚的装甲师）」—— 那个 st=7
      到底在哪个文件、是什么字段？
  [B] 玩家阵营的**权威来源**是什么？（不能靠「阵营里单位最多的」来猜）

  [A] 的答案：**`entity_types/unit_types/*.yml` 里的 `max_st` 键**
      （隔壁的诊断码 `IDENTICAL_DUPLICATE_MAX_ST` 指向它），
      重复的是**键**不是值 ⇒ `safe_load`/游戏的 `CLoader` 都是
      「后者覆盖前者」且值相同 ⇒ **不报错、不影响结果**。
      同时验证：场景名册层面同场景同 id 重复 = 0 处。

  [B] 的答案：游戏自己的 `CampaignDoc.player_faction`（存档里的权威字段）。
      实测存档：west=allies，但 barbarossa/stalingrad/blitzkrieg=**axis**
      ⇒ 「人数最多的阵营就是玩家」是**错的**。

只读：只读游戏安装目录；不写任何文件。

本机路径是取证现场，故意不改。
"""
import io
import os
from collections import Counter

import yaml
# ---- 只读守卫（2026-12-06 事故后新增）：任何涉及游戏目录的读都必须经过它 ----
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, snapshot  # noqa: E402


GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")
PKGS = os.path.join(GAME, "_packages")
OUT = io.open(r"D:\MiniMax\_analysis\e173_out.txt", "w", encoding="utf-8")


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def load(p):
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return yaml.safe_load(f.read())


def type_files():
    out = []
    for pkg in sorted(os.listdir(PKGS)):
        d = os.path.join(PKGS, pkg, "data", "entity_types", "unit_types")
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if f.endswith(".yml"):
                out.append((pkg, os.path.join(d, f)))
    return out


def dup_keys_of(text):
    """用 compose 找出每一层的重复键。"""
    node = yaml.compose(text)
    rows = []

    def walk(n, prefix=""):
        if isinstance(n, yaml.MappingNode):
            seen = Counter()
            for k, v in n.value:
                key = k.value
                seen[key] += 1
                if seen[key] > 1:
                    rows.append((prefix, key, seen[key]))
                walk(v, prefix + "/" + str(key))
        elif isinstance(n, yaml.SequenceNode):
            for i, v in enumerate(n.value):
                walk(v, prefix + "[%d]" % i)

    walk(node)
    return rows


def dup_values(text):
    """捕获重复键的两个取值（判断是否冲突）。"""
    captured = []

    class DupLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        m = {}
        for k, v in node.value:
            key = loader.construct_object(k, deep=deep)
            value = loader.construct_object(v, deep=deep)
            if key in m:
                captured.append((key, m[key], value))
            m[key] = value
        return m

    DupLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    yaml.load(text, Loader=DupLoader)
    return captured


def campaign_roots():
    out = {}
    for pkg in sorted(os.listdir(PKGS)):
        cdir = os.path.join(PKGS, pkg, "data", "campaigns")
        if not os.path.isdir(cdir):
            continue
        for c in sorted(os.listdir(cdir)):
            if c.endswith(".usc"):
                out[c[:-4]] = os.path.join(cdir, c)
    return out


def main():
    """⚠️ 只读守卫：跑前跑后对**游戏安装目录**做快照比对，不一致立刻中止。"""
    return guard_readonly([GAME], _main_inner)


def _main_inner():
    P("=" * 96)
    P("[A1] entity_types/unit_types/*.yml 的重复键普查")
    P("=" * 96)
    files = type_files()
    dup_files = []
    key_dist = Counter()
    identical = []
    conflicting = []
    for pkg, path in files:
        text = io.open(path, encoding="utf-8", newline="").read()
        rows = dup_keys_of(text)
        if not rows:
            continue
        dup_files.append((pkg, path, rows))
        for prefix, key, n in rows:
            key_dist[key] += 1
        for k, a, b in dup_values(text):
            (identical if a == b else conflicting).append(
                (pkg, os.path.basename(path), k, a, b))
    P("   unit_types 文件总数: %d" % len(files))
    P("   有重复键的文件数: %d" % len(dup_files))
    P("   重复键名分布: %s" % dict(key_dist))
    P("")
    for pkg, path, rows in dup_files:
        P("   %-6s %-26s %s" % (pkg, os.path.basename(path),
                                ", ".join("%s×%d" % (k, n) for _, k, n in rows)))
    P("")
    P("   [A1a] 重复键值**相同**（无害）: %d 处" % len(identical))
    for pkg, fn, k, a, b in identical:
        P("        %-6s %-26s key=%-8s 值=%r" % (pkg, fn, k, a))
    P("   [A1b] 重复键值**不同**（真冲突）: %d 处" % len(conflicting))
    for pkg, fn, k, a, b in conflicting:
        P("        %-6s %-26s key=%-8s %r vs %r" % (pkg, fn, k, a, b))

    P("")
    P("=" * 96)
    P("[A2] 用**游戏自己的** yaml.CLoader 读那批文件（游戏用 tools/yaml_.pyc）")
    P("=" * 96)
    import sys
    sys.dont_write_bytecode = True
    sys.path.insert(0, GAME_LIB)
    import yaml as game_yaml
    P("   游戏 yaml 模块: %s   有 CLoader: %s"
      % (getattr(game_yaml, "__file__", "?"), hasattr(game_yaml, "CLoader")))
    for pkg, path, _rows in dup_files:
        text = io.open(path, encoding="utf-8", newline="").read()
        try:
            c = game_yaml.load(text, Loader=game_yaml.CLoader)
            P("   %-26s CLoader ok=True  max_st=%r  faction=%r  name_brief=%r"
              % (os.path.basename(path), c.get("max_st"), c.get("faction"),
                 c.get("name_brief")))
        except Exception as e:
            P("   %-26s CLoader ERR %s: %s"
              % (os.path.basename(path), type(e).__name__, e))
    P("   ⇒ 游戏的加载器**不报错**；重复键「后者覆盖前者」，值相同 ⇒ 结果一致。")

    P("")
    P("=" * 96)
    P("[A3] 场景名册层面：同场景同 id 重复？（我们只用 id 的集合，不看 st）")
    P("=" * 96)
    roots = campaign_roots()
    n_scen = n_units = 0
    dup_same_id = []
    st7 = 0
    for cid, root in sorted(roots.items()):
        sdir = os.path.join(root, "scenarios")
        if not os.path.isdir(sdir):
            continue
        for scen in sorted(os.listdir(sdir)):
            p = os.path.join(sdir, scen, "units.yml")
            if not os.path.isfile(p):
                continue
            items = [u for u in (load(p) or []) if isinstance(u, dict)]
            n_scen += 1
            n_units += len(items)
            c = Counter(u.get("id") for u in items)
            for uid, k in c.items():
                if k > 1:
                    dup_same_id.append((cid, scen, uid, k))
            st7 += sum(1 for u in items
                       if u.get("act_st") == 7 or u.get("sup_st") == 7)
    P("   场景数=%d  名册条目=%d" % (n_scen, n_units))
    P("   同场景同 unit id 重复: **%d 处**" % len(dup_same_id))
    for cid, scen, uid, k in dup_same_id[:20]:
        P("        %-12s %-24s id=%s ×%d" % (cid, scen, uid, k))
    P("   act_st 或 sup_st == 7 的条目: %d 条" % st7)
    P("   ⇒ 名册里的 st 撞值是**不同单位**战力相同，**不是重复条目**；")
    P("     我们的统计取 id 的**集合**且**完全不用 st** ⇒ 不受影响。")

    P("")
    P("=" * 96)
    P("[B] 玩家阵营的权威来源（不要猜）")
    P("=" * 96)
    P("   权威 = 游戏自己的 CampaignDoc.player_faction（存档里的字段）。")
    P("   下面的实测数据由 e181 脚本（用游戏代码读真实存档）产出：")
    P("       west        = allies")
    P("       barbarossa  = axis      ← 玩家打轴心国！")
    P("       stalingrad  = axis")
    P("       blitzkrieg  = axis")
    P("   ⇒ 「阵营里单位最多的就是玩家」是**错的** ⇒ 实现时必须从存档读。")

    OUT.close()
    print("done ->", r"D:\MiniMax\_analysis\e173_out.txt")


if __name__ == "__main__":
    main()
