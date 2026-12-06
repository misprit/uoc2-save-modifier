# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录** ⇒ 跑前跑后对游戏目录做**快照比对**
   （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
E174: 与隔壁研究的对照 —— 玩家阵营取存档里的权威 `player_faction`

取证目标：我们的独立复算能不能和隔壁项目
（统一指挥2战役数据研究_项目/release-data/campaigns/*.json）对上？

⚠️ 三个口径（都是踩过的坑，少一个就会误判成「对不上」）：
  1. **玩家阵营从存档读**（`CampaignDoc.player_faction`），**不能猜**
     —— 实测 west=allies，但 barbarossa/stalingrad/blitzkrieg=**axis**；
  2. **场景名册读三个文件**：`units.yml` + `enroute_units.yml` +
     `prepositioned_assets.yml`（游戏 `_load_scenario_unit_ids` 的口径）——
     只读 `units.yml` 会漏掉登陆/空降/在途单位；
  3. **变体名册不算**（游戏算历史线时不读 `variants/`）。

对照内容：每个场景 base 配置的「我方单位数」
  我们 = 游戏包名册 ∩ 玩家阵营单位
  隔壁 = release-data/campaigns/<战役>.json 的 counts.friendly

只读：只读游戏安装目录 + 隔壁项目的产物；不写任何东西。

用法：
  python 证据脚本\\e174_vs_neighbor.py <存档路径> [...]
  （存档用于取权威 player_faction；缺省则只跑「各阵营各算一遍」的实验）
"""
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
from collections import Counter

import yaml
# ---- 只读守卫（2026-12-06 事故后新增）：任何涉及游戏目录的读都必须经过它 ----
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, snapshot  # noqa: E402


GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")
PKGS = os.path.join(GAME, "_packages")
NEIGHBOR_DIR = (r"E:\Workspace\projects\统一指挥数据整理"
                 r"\统一指挥2战役数据研究_项目\release-data\campaigns")
OUT = io.open(r"D:\MiniMax\_analysis\e174_out.txt", "w", encoding="utf-8")


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def load(p):
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return yaml.safe_load(f.read())


def find_root(cid):
    for pkg in sorted(os.listdir(PKGS)):
        d = os.path.join(PKGS, pkg, "data", "campaigns", cid + ".usc")
        if os.path.isdir(d):
            return d
    return None


_fac = {}


def unit_faction(tk):
    if tk in _fac:
        return _fac[tk]
    v = None
    for pkg in sorted(os.listdir(PKGS)):
        p = os.path.join(PKGS, pkg, "data", "entity_types", "unit_types",
                         str(tk) + ".yml")
        if os.path.isfile(p):
            v = (load(p) or {}).get("faction")
            break
    _fac[tk] = v
    return v


def game_roster(scen_dir):
    """游戏口径：units.yml + enroute_units.yml + prepositioned_assets.yml。"""
    ids = set()
    p = os.path.join(scen_dir, "units.yml")
    if os.path.isfile(p):
        for u in (load(p) or []):
            if isinstance(u, dict) and u.get("id") is not None:
                ids.add(u["id"])
    for fn in ("enroute_units.yml", "prepositioned_assets.yml"):
        p = os.path.join(scen_dir, fn)
        if not os.path.isfile(p):
            continue
        for e in (load(p) or []):
            if isinstance(e, dict):
                uu = e.get("unit")
                if isinstance(uu, dict) and uu.get("id") is not None:
                    ids.add(uu["id"])
    return ids


def setup_game():
    sys.dont_write_bytecode = True
    sys.frozen = True
    sys.executable = os.path.join(GAME, "uoc2.exe")
    for d in (GAME, GAME_LIB, os.path.join(GAME, "bin", "win64")):
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
    sys.path.insert(0, GAME_LIB)
    from uoc2.globals import app
    from uoc2.paths import init_paths
    from uoc2.settings import init_settings
    from uoc2.constants import init_constants
    app.paths = init_paths()
    app.paths.init_packages()
    gp = app.paths._game_package_dir
    if os.path.isdir(gp):
        for name in sorted(os.listdir(gp)):
            p = os.path.join(gp, name)
            if os.path.isdir(p) and name not in app.paths._packages:
                app.paths._packages.append(p)
    user_dir = os.path.dirname(app.paths.settings_file)
    app.settings, app.settings_rw = init_settings(user_dir)
    app.constants = init_constants()
    return app


def read_player_factions(save_paths):
    """用游戏自己的代码从存档读 player_faction（权威）。"""
    if not save_paths:
        return {}
    setup_game()
    from uoc2.state.campaign.campaign import Campaign
    out = {}
    for src in save_paths:
        if not os.path.isfile(src):
            continue
        tmpdir = tempfile.mkdtemp(prefix="uoc2_pf_")
        dst = os.path.join(tmpdir, os.path.basename(src))
        shutil.copy2(src, dst)
        try:
            camp = Campaign.load(dst)
            out[camp.campaign_id] = getattr(camp.campaign_doc, "player_faction", None)
            P("   存档 %-42s → 战役 %-12s player_faction=%r"
              % (os.path.basename(src), camp.campaign_id, out[camp.campaign_id]))
        except Exception:
            P("   存档 %s 读取失败: %s" % (src, traceback.format_exc()[-500:]))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return out


def main():
    """⚠️ 只读守卫：跑前跑后对**游戏安装目录**做快照比对，不一致立刻中止。"""
    return guard_readonly([GAME], _main_inner)


def _main_inner():
    saves = sys.argv[1:]
    P("=" * 96)
    P("[A] 从存档读权威 player_faction")
    P("=" * 96)
    pf_of = read_player_factions(saves)

    campaigns = sorted(f[:-5] for f in os.listdir(NEIGHBOR_DIR)
                       if f.endswith(".json"))
    P("")
    P("=" * 96)
    P("[B] 逐战役：各候选阵营各算一遍，看哪个能全中")
    P("=" * 96)
    tally = Counter()
    for cid in campaigns:
        nb = json.load(io.open(os.path.join(NEIGHBOR_DIR, cid + ".json"),
                               encoding="utf-8"))
        hist = nb["routes"]["historical"]
        root = find_root(cid)
        if root is None:
            P("   %-12s [本机游戏包无此战役] —— **隔壁数据与本机安装错位**" % cid)
            tally["missing_campaign"] += 1
            continue
        camp_units = load(os.path.join(root, "units.yml")) or []
        type_of = {u["id"]: u.get("type") for u in camp_units
                   if isinstance(u, dict) and u.get("id") is not None}
        sdir = os.path.join(root, "scenarios")
        nb_base = {}
        for cfg_key, blk in hist["scenes"].items():
            parts = json.loads(cfg_key)
            scen = parts[3]
            variant = parts[4] if len(parts) > 4 else "base"
            if variant != "base":
                continue
            nb_base[scen] = (blk.get("counts") or {}).get("friendly")

        facs = sorted({unit_faction(tk) for tk in type_of.values()
                       if unit_faction(tk)})
        res = {}
        for f in facs:
            ids = {uid for uid, tk in type_of.items()
                   if unit_faction(tk) == f}
            ok = tot = 0
            diffs = []
            for scen, nb_n in sorted(nb_base.items()):
                sd = os.path.join(sdir, scen)
                if not os.path.isdir(sd):
                    continue
                tot += 1
                mine = len(game_roster(sd) & ids)
                if mine == nb_n:
                    ok += 1
                else:
                    diffs.append((scen, mine, nb_n))
            res[f] = (ok, tot, diffs)

        pf = pf_of.get(cid)
        parts_txt = "  ".join("%s:%d/%d" % (f, res[f][0], res[f][1]) for f in facs)
        P("")
        P("   %-12s 存档阵营=%-8s | %s" % (cid, pf or "(无存档)", parts_txt))
        if pf and pf in res:
            ok, tot, diffs = res[pf]
            tally["agree"] += ok
            tally["total"] += tot
            for scen, a, b in diffs[:8]:
                P("        DIFF %-26s 我们=%d 隔壁=%s" % (scen, a, b))
        # 全中的阵营（用于无存档战役反推）
        full = [f for f in facs if res[f][1] and res[f][0] == res[f][1]]
        if full:
            P("        ✅ 能全中的阵营: %s" % full)

    P("")
    P("=" * 96)
    P("[总计] 用存档权威阵营: 一致 %d / %d" % (tally["agree"], tally["total"]))
    P("=" * 96)
    OUT.close()
    print("done ->", r"D:\MiniMax\_analysis\e174_out.txt")


if __name__ == "__main__":
    main()
