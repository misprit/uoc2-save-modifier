# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录**与**玩家存档（只读）** ⇒ 跑前跑后对**严格路径**
   做快照比对（文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
   ⇒ 本脚本**不构造**任何游戏序列化对象；存档一律**复制到临时目录**再加载。

   守卫范围（2026-12-06 收窄，用户拍板）：只守
   `_packages/*/data/campaigns` + `lib/tools` + `lib/uoc2/state/{campaign,
   scenario,gamelike}`；其余（mod 领地）只记录、不中止 —— 因为游戏目录是
   兄弟 mod 项目的开发现场，实测有安装器在运行期间往 `lib/uoc2/state/game/`
   写 `undo_*.pyc`（`CreationTime` 落在运行窗口内、`LastWriteTime` 保留自
   mod 构建时间）。

E177: 分支「玩家到底能选哪些计划」—— `Campaign.get_front_plans` 逐点对拍

取证目标
--------
步骤 2b 的缺口：分支（`alternatives`）的**可选性**规则只在字节码里读过，
没有与游戏自己的运行结果对拍。扩展口径要回答「这条分支现在能不能选」，
而游戏真值只有一个入口：`Campaign.get_front_plans(front_name)`。

本脚本做的事
------------
对每个战役存档（复制到临时目录后加载），对每条战线、每场会议、每条轨道的
每个前段（`prev`）、对若干 token 集（空 / 存档实际持有 / 该战线全部 /
逐个 token）、对两种状态（会议中 / 会议外）：

  * 用**游戏自己的** `camp.get_front_plans(front)` 取真值：
    `plans[0].plan_name`（默认计划）+ `plans[1:]`（付费分支，含 `possible`）；
  * 用**我们的**规则复算（`appearances._save_front_tracks` 解析的轨道图 +
    `appearances.alt_available` 门槛）：
      - 默认计划 = `default_segment`，被**最后一个**「`cost == 0` 且门槛通过」
        的免费分支顶替（游戏循环不 break ⇒ 最后一个）；
      - 会议中：付费分支只有门槛通过才列出；
      - 会议外：付费分支全列出，`possible` = 理论门槛
        （`__segment` 门槛我们按严格口径，故**跳过**含 `__segment` 的分支）；
  * 另做**数据层对拍**：我们解析的 `tracks`（键 / `default_segment` /
    `alternatives` 的 segment+cost+tokens）与游戏 `conf.tracks` 逐项比较。

状态怎么造（都在**存档副本**的内存里改，不写盘）
----------------------------------------------
* `Campaign.in_state_conference` 是**只读属性**：
  `all(not f.segment for f in in_state.fronts.values()) and not in_state.segment_finished`
  ⇒ 会议中：把**所有**战线的 `segment` 置 None；会议外：只给目标战线设 `segment=prev`。
* 会议外时游戏用 `get_following_conference(in_state.conference)`
  （= `campaign_doc.get_all_conferences()` 里的下一场）⇒ 把 `in_state.conference`
  设成目标会议在**全局序**里的前一场；第一场没有前驱 ⇒ 跳过会议外这一半。
* `camp.tokens` 是普通属性 ⇒ 直接替换。

只读：不写游戏目录、不写玩家存档（存档只复制到 `tempfile.mkdtemp()`）。
"""
import io
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping

_sys = sys
_here = os.path.dirname(os.path.abspath(__file__))
_sys.path.insert(0, _here)
_sys.path.insert(0, os.path.join(_here, "..", "..", "src"))
_sys.path.insert(0, os.path.join(_here, "..", ".."))
from _guard import guard_readonly  # noqa: E402

GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")
OUT_PATH = os.path.join(_here, "..", "..", ".scratch", "e177_out.txt")
OUT = None

STRICT = []
_pkgs = os.path.join(GAME, "_packages")
if os.path.isdir(_pkgs):
    for _n in sorted(os.listdir(_pkgs)):
        _d = os.path.join(_pkgs, _n, "data", "campaigns")
        if os.path.isdir(_d):
            STRICT.append(_d)
for _rel in ("lib/tools", "lib/uoc2/state/campaign", "lib/uoc2/state/scenario",
             "lib/uoc2/state/gamelike"):
    _d = os.path.join(GAME, _rel.replace("/", os.sep))
    if os.path.isdir(_d):
        STRICT.append(_d)


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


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


def cost_of(a):
    try:
        return int(a.get("cost"))
    except (TypeError, ValueError):
        return 1


def our_offering(tracks, conf_name, prev, avail):
    """我们的规则：单会议里「游戏会提供的计划」。

    返回 `(默认计划段, 付费分支列表)`；轨道查不到 ⇒ `(None, [])`。
    """
    tm = tracks.get(conf_name) or {}
    data = next(iter(tm.values()), None) if prev is None else tm.get(prev)
    if not isinstance(data, Mapping):
        return None, []
    default = data.get("default_segment")
    alts = [a for a in (data.get("alternatives") or [])
            if isinstance(a, Mapping)]
    free = [a for a in alts if cost_of(a) == 0 and avail(a)]
    if free:
        default = free[-1].get("segment")      # 游戏循环不 break ⇒ 最后一个
    paid = [a for a in alts if cost_of(a) != 0]
    return default, paid


def _main_inner():
    setup_game()
    from tests._helpers import save_root
    from uoc2.state.campaign.campaign import Campaign
    import save_modifier_core.appearances as ap
    from save_modifier_core import open_save

    d = save_root() / "campaigns"
    saves = [p for p in sorted(d.glob("*.usg")) if "BACKUP" not in p.name]
    P("存档：%s" % ([p.name for p in saves],))

    total_checked = total_bad = total_data_bad = 0

    for p in saves:
        tmp = tempfile.mkdtemp(prefix="uoc2_e177_")
        try:
            dst = os.path.join(tmp, p.name)
            shutil.copy2(str(p), dst)
            camp = Campaign.load(dst)
            P("=" * 78)
            P("存档 %s campaign=%s" % (p.name, camp.campaign_id))

            with open_save(str(p)) as save:
                for fname in camp.in_state.fronts.keys():
                    tracks = ap._save_front_tracks(save, fname)
                    front = camp.campaign_doc.get_front(fname)
                    confs = front.conferences.conferences

                    # ---- 数据层对拍 ----
                    for conf in confs:
                        ours = tracks.get(conf.name)
                        if ours is None:
                            P("  !! %s/%s 我们没有这场会议" % (fname, conf.name))
                            total_data_bad += 1
                            continue
                        g = conf.tracks
                        gk, ok = set(g.keys()), set(ours.keys())
                        if gk != ok:
                            P("  !! %s/%s 轨道键不一致 我们=%s 游戏=%s"
                              % (fname, conf.name, sorted(ok), sorted(gk)))
                            total_data_bad += 1
                        for prev in sorted(gk & ok):
                            gd, od = g[prev], ours[prev]
                            gdef = getattr(gd, "default_segment", None)
                            odef = od.get("default_segment")
                            galts = [(a.segment, a.cost,
                                      tuple(tuple(t) for t in (a.tokens or [])))
                                     for a in (getattr(gd, "alternatives", None)
                                               or [])]
                            oalts = [(a.get("segment"), cost_of(a),
                                      tuple(tuple(t) for t in (a.get("tokens")
                                                               or [])))
                                     for a in (od.get("alternatives") or [])]
                            if gdef != odef or galts != oalts:
                                P("  !! %s/%s prev=%s 不一致\n     游戏=%r\n"
                                  "     我们=%r"
                                  % (fname, conf.name, prev,
                                     (gdef, galts), (odef, oalts)))
                                total_data_bad += 1
                    P("  %s：数据层对拍完成（%d 场会议）" % (fname, len(confs)))

                    # ---- 逐点对拍 ----
                    all_tokens = set()
                    for conf in confs:
                        for _prev, tv in (tracks.get(conf.name) or {}).items():
                            for a in (tv.get("alternatives") or []):
                                for t in (a.get("tokens") or []):
                                    all_tokens.add((str(t[0]), str(t[1])))
                    base_tokens = set(tuple(t) for t in (camp.tokens or ()))
                    variants = [("空", set()), ("存档", set(base_tokens)),
                                ("全", set(all_tokens))]
                    for t in sorted(all_tokens):
                        variants.append(("单:%s" % (t,), {t}))

                    saved_games = camp.get_saved_games()
                    cur_scen = getattr(camp.in_state, "scenario", None)
                    global_confs = list(camp.campaign_doc.get_all_conferences())
                    n_checked = n_bad = 0

                    for conf in confs:
                        try:
                            gidx = global_confs.index(conf.name)
                        except ValueError:
                            gidx = -1
                        for prev in sorted((tracks.get(conf.name) or {}).keys()):
                            for label, toks in variants:
                                for in_conf in (True, False):
                                    if (not in_conf) and gidx <= 0:
                                        continue    # 没有前驱会议 ⇒ 走不到
                                    camp.tokens = set(toks)
                                    camp.in_state.segment_finished = False
                                    fs = camp.in_state.fronts[fname]
                                    fs.played_segments = [prev]
                                    fs.approved_plan = None
                                    fs.tmp_approved_plan = None
                                    for _f2, f2 in camp.in_state.fronts.items():
                                        f2.segment = None
                                    if in_conf:
                                        camp.in_state.conference = conf.name
                                    else:
                                        camp.in_state.conference = \
                                            global_confs[gidx - 1]
                                        fs.segment = prev
                                    reality = set()
                                    for _f2, f2 in camp.in_state.fronts.items():
                                        if getattr(f2, "segment", None):
                                            reality.add(str(f2.segment))
                                        for s in (getattr(f2, "played_segments",
                                                          None) or ()):
                                            reality.add(str(s))
                                    try:
                                        fp = camp.get_front_plans(fname)
                                    except Exception as exc:
                                        P("  !! get_front_plans 抛 %r "
                                          "(%s/%s prev=%s %s in_conf=%s)"
                                          % (exc, fname, conf.name, prev,
                                             label, in_conf))
                                        n_bad += 1
                                        continue
                                    if fp is None:
                                        continue
                                    gdef = fp.plans[0].plan_name
                                    galts = [(pl.plan_name, pl.cost, pl.possible)
                                             for pl in fp.plans[1:]]

                                    def mk(theo):
                                        def _a(alt):
                                            return ap.alt_available(
                                                alt, player_tokens=toks,
                                                current_scenario=cur_scen,
                                                passed=saved_games,
                                                segment_gate=reality,
                                                theoretical=theo)
                                        return _a

                                    odef, opaid = our_offering(
                                        tracks, conf.name, prev, mk(False))
                                    n_checked += 1
                                    bad = []
                                    if odef != gdef:
                                        bad.append("default 我们=%r 游戏=%r"
                                                   % (odef, gdef))
                                    if in_conf:
                                        ours_paid = sorted(
                                            a.get("segment") for a in opaid
                                            if mk(False)(a))
                                        game_paid = sorted(x[0] for x in galts)
                                        if ours_paid != game_paid:
                                            bad.append("付费列表 我们=%s 游戏=%s"
                                                       % (ours_paid, game_paid))
                                    else:
                                        ours_all = sorted(a.get("segment")
                                                          for a in opaid)
                                        game_all = sorted(x[0] for x in galts)
                                        if ours_all != game_all:
                                            bad.append("付费列表 我们=%s 游戏=%s"
                                                       % (ours_all, game_all))
                                        else:
                                            for a in opaid:
                                                if any(str(t[0]) == "__segment"
                                                       for t in (a.get("tokens")
                                                                 or [])):
                                                    continue    # 见 docstring
                                                gpos = [x[2] for x in galts
                                                        if x[0] == a.get("segment")]
                                                opos = bool(mk(True)(a))
                                                if gpos and bool(gpos[0]) != opos:
                                                    bad.append(
                                                        "possible %s 我们=%r "
                                                        "游戏=%r"
                                                        % (a.get("segment"),
                                                           opos, gpos[0]))
                                    if bad:
                                        n_bad += 1
                                        P("  ✗ %s/%s prev=%s tokens=%s "
                                          "in_conf=%s: %s"
                                          % (fname, conf.name, prev, label,
                                             in_conf, "；".join(bad)))
                    P("  %s：逐点对拍 %d 组，不一致 %d 组" % (fname, n_checked,
                                                        n_bad))
                    total_checked += n_checked
                    total_bad += n_bad
        except Exception as exc:
            import traceback
            P("!! %s: %r" % (p.name, exc))
            P(traceback.format_exc())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    P("")
    P("总计：逐点对拍 %d 组，不一致 %d 组；数据层不一致 %d 处"
      % (total_checked, total_bad, total_data_bad))
    P("结论：%s" % ("与游戏完全一致" if not total_bad and not total_data_bad
                    and total_checked else "仍有不一致"))
    return 0 if (not total_bad and not total_data_bad and total_checked) else 1


def main():
    global OUT
    os.makedirs(os.path.dirname(os.path.abspath(OUT_PATH)), exist_ok=True)
    OUT = io.open(OUT_PATH, "w", encoding="utf-8", newline="")
    try:
        return guard_readonly(STRICT, _main_inner)
    finally:
        OUT.close()


if __name__ == "__main__":
    rc = main()
    print("EXIT=%d  输出=%s" % (rc, os.path.abspath(OUT_PATH)))
    sys.exit(rc)
