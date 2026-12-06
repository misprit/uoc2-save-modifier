# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录** ⇒ 跑前跑后对游戏目录做**快照比对**
   （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
E172: 「单位后续还会登场几次」—— 同源对照（游戏自己的算法 vs 我们的独立复算）

取证目标：
  1) 用**游戏自己的代码**（uoc2.state.campaign.campaign.Campaign）加载真实存档，
     跑它自己的 Campaign._find_unit_appearances，产出权威真值；
  2) 用**我们独立写的**复算（不 import 游戏代码，只读游戏包 YAML），
     逐单位对照真值。

⚠️ 为什么能直接跑游戏代码：
  - 随包 Python 3.14.3 的 magic（2b0e0d0a）与游戏的 .pyc **完全一致**
    ⇒ 游戏字节码能被随包 Python 直接加载；
  - 游戏的 numpy 是 cp314 扩展 ⇒ 需要把游戏目录加进 DLL 搜索路径
    （os.add_dll_directory）；
  - 游戏 exe 是 frozen 打包 ⇒ init_paths() 在 frozen 下把 root_dir 取成
    「exe 所在目录」= 游戏根目录；非 frozen 会退化成 lib\，差一层
    ⇒ 这里模拟 frozen 布局；
  - _build_package_list 靠 STEAM_OWN 判定 DLC 所有权，无 Steam 会话时
    **所有游戏包都被跳过** ⇒ 这里把已安装的游戏包目录补进 paths._packages。

安全：
  - sys.dont_write_bytecode=True ⇒ 不往游戏目录写 .pyc
  - 玩家存档**只读**：先复制到临时目录再加载
  - 不碰玩家存档目录，不写游戏目录

用法：
  python 证据脚本\\e172_appearances_truth.py <存档路径>
"""
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
from collections import defaultdict

import yaml
# ---- 只读守卫（2026-12-06 事故后新增）：任何涉及游戏目录的读都必须经过它 ----
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, snapshot  # noqa: E402


GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")
PKGS = os.path.join(GAME, "_packages")
OUT = io.open(r"D:\MiniMax\_analysis\e172_out.txt", "w", encoding="utf-8")


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def load(p):
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return yaml.safe_load(f.read())


# ------------------------------------------------------------------ 游戏侧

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
    # 补游戏包（无 Steam 会话时 STEAM_OWN 判定会跳过它们）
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


def game_truth(save_path):
    """用游戏自己的代码跑 _find_unit_appearances，返回 (真值, 存档状态)。"""
    tmpdir = tempfile.mkdtemp(prefix="uoc2_truth_")
    dst = os.path.join(tmpdir, os.path.basename(save_path))
    shutil.copy2(save_path, dst)

    setup_game()
    from uoc2.state.campaign.campaign import Campaign
    camp = Campaign.load(dst)

    state = {
        "campaign_id": camp.campaign_id,
        "current": camp.get_last_game_scenario_name(),
        "saved": set(camp.get_saved_games()),
        "fronts": {},
    }
    for k, v in camp.in_state.fronts.items():
        state["fronts"][k] = {
            "segment": getattr(v, "segment", None),
            "played_segments": list(getattr(v, "played_segments", []) or []),
        }

    class _G:
        pass
    g = _G()
    camp._find_unit_appearances(g, state["current"])
    truth = {int(k): int(v) for k, v in g._unit_appearances.items()}
    shutil.rmtree(tmpdir, ignore_errors=True)
    return truth, state


# ------------------------------------------------------------------ 我们侧

class Pkg:
    """只读游戏包（不 import 游戏代码）。"""

    def __init__(self, cid):
        self.root = None
        for pkg in sorted(os.listdir(PKGS)):
            d = os.path.join(PKGS, pkg, "data", "campaigns", cid + ".usc")
            if os.path.isdir(d):
                self.root = d
                break
        self._cache = {}

    def y(self, rel):
        if rel not in self._cache:
            p = os.path.join(self.root, rel)
            self._cache[rel] = load(p) if os.path.isfile(p) else None
        return self._cache[rel]

    def conferences(self, front):
        d = os.path.join(self.root, "fronts", front, "conferences")
        if not os.path.isdir(d):
            return []
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".yml"))

    def conference(self, front, ck):
        return self.y(os.path.join("fronts", front, "conferences", ck + ".yml"))

    def segment(self, front, sk):
        return self.y(os.path.join("fronts", front, "segments", sk, "data.yml"))

    def segment_unit_types(self, front, sk):
        return self.y(os.path.join("fronts", front, "segments", sk,
                                   "unit_types.yml")) or {}

    def scenario_unit_ids(self, sid):
        """游戏口径：units.yml + enroute_units.yml + prepositioned_assets.yml。"""
        out = set()
        raw = self.y(os.path.join("scenarios", sid, "units.yml"))
        for item in (raw or []):
            if isinstance(item, dict) and item.get("id") is not None:
                out.add(item["id"])
        for fn, in_unit in (("enroute_units.yml", True),
                            ("prepositioned_assets.yml", True)):
            raw = self.y(os.path.join("scenarios", sid, fn))
            for item in (raw or []):
                if not isinstance(item, dict):
                    continue
                u = item.get("unit") if in_unit else None
                if isinstance(u, dict) and u.get("id") is not None:
                    out.add(u["id"])
        return out

    def unit_faction(self, type_key):
        for pkg in sorted(os.listdir(PKGS)):
            p = os.path.join(PKGS, pkg, "data", "entity_types", "unit_types",
                             str(type_key) + ".yml")
            if os.path.isfile(p):
                return (load(p) or {}).get("faction")
        return None


def our_calc(campaign_id, state, player_faction="allies"):
    """独立复刻 campaign.py:725 的 _find_unit_appearances 语义。"""
    pkg = Pkg(campaign_id)
    passed = set(state["saved"]) | {state["current"]}

    type_of = {}
    for u in (pkg.y("units.yml") or []):
        if isinstance(u, dict) and u.get("id") is not None:
            type_of[u["id"]] = u.get("type")
    player_ids = {uid for uid, tk in type_of.items()
                  if pkg.unit_faction(tk) == player_faction}

    d = defaultdict(int)
    add_to_unit = defaultdict(set)
    detail = []

    for front, fdata in state["fronts"].items():
        confs = pkg.conferences(front)
        # 段 → 会议（反查 tracks 的 default_segment）
        seg_to_conf = {}
        for ck in confs:
            for tv in ((pkg.conference(front, ck) or {}).get("tracks") or {}).values():
                ds = (tv or {}).get("default_segment")
                if ds:
                    seg_to_conf.setdefault(ds, ck)
        cur_conf = seg_to_conf.get(fdata["segment"])
        chain = []
        if cur_conf is not None:
            for ck in confs[confs.index(cur_conf):]:
                nxt = None
                for tv in ((pkg.conference(front, ck) or {}).get("tracks") or {}).values():
                    if (tv or {}).get("default_segment"):
                        nxt = tv["default_segment"]
                        break
                if nxt and nxt not in chain:
                    chain.append(nxt)
        scenarios = []
        for sk in chain:
            for step in ((pkg.segment(front, sk) or {}).get("situations") or []):
                for sc in (step or []):
                    if sc not in scenarios:
                        scenarios.append(sc)
        detail.append((front, chain, scenarios))
        for sc in scenarios:
            if sc in passed:
                continue
            for uid in (pkg.scenario_unit_ids(sc) & player_ids):
                d[uid] += 1
        for sk in chain:
            for frm, to in pkg.segment_unit_types(front, sk).items():
                # 字节码口径：from/to 都必须是 int
                if isinstance(frm, int) and isinstance(to, int):
                    add_to_unit[frm].add(to)

    copy_d = dict(d)
    for frm, tos in add_to_unit.items():
        for to in tos:
            d[frm] += copy_d.get(to, 0)
    return dict(d), detail


def main():
    """⚠️ 只读守卫：跑前跑后对**游戏安装目录**做快照比对，不一致立刻中止。"""
    return guard_readonly([GAME], _main_inner)


def _main_inner():
    save = sys.argv[1] if len(sys.argv) > 1 else None
    if not save:
        P("用法: e172_appearances_truth.py <存档路径>")
        OUT.close()
        return 1
    P("=" * 96)
    P("存档: %s" % save)
    P("=" * 96)
    try:
        truth, state = game_truth(save)
    except Exception:
        P("游戏侧失败:")
        P(traceback.format_exc()[-3000:])
        OUT.close()
        return 2

    P("")
    P("[游戏侧] Campaign._find_unit_appearances 的权威结果")
    P("   campaign_id = %s   当前场景 = %s" % (state["campaign_id"], state["current"]))
    P("   已通过场景 = %s" % sorted(state["saved"]))
    for k, v in sorted(state["fronts"].items()):
        P("   front %-8s segment=%s played=%s" % (k, v["segment"], v["played_segments"]))
    P("   真值单位数 = %d" % len(truth))

    ours, detail = our_calc(state["campaign_id"], state)
    P("")
    P("[我们侧] 独立复算")
    for front, chain, scenarios in detail:
        P("   front %-8s 未来段=%d 场景=%d" % (front, len(chain), len(scenarios)))
        P("      段: %s" % chain)
        P("      场景: %s" % scenarios)
    P("   复算单位数 = %d" % len(ours))

    keys = set(truth) | set(ours)
    same = 0
    diffs = []
    for k in sorted(keys):
        if truth.get(k) == ours.get(k):
            same += 1
        else:
            diffs.append((k, truth.get(k), ours.get(k)))
    P("")
    P("=" * 96)
    P("[对照] 单位 %d 个   完全一致 %d   不一致 %d"
      % (len(keys), same, len(diffs)))
    P("=" * 96)
    for k, a, b in diffs[:60]:
        P("   unit %-6s 游戏=%s 我们=%s" % (k, a, b))
    if not diffs:
        P("   ✅ 逐单位完全一致（差值全为 0）")

    OUT.close()
    print("done ->", r"D:\MiniMax\_analysis\e172_out.txt")
    return 0 if not diffs else 3


if __name__ == "__main__":
    sys.exit(main())
