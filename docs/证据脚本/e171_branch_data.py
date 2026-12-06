# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录** ⇒ 跑前跑后对游戏目录做**快照比对**
   （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
E171: 「单位后续还会登场几次」—— 游戏包分支数据覆盖率 + 运行时成本

取证目标（推翻旧前提「游戏包推不出分支数据、必须搬隔壁项目的数据」）：

  [A] 游戏包里到底有没有分支数据？
      - fronts/<战线>/conferences/*.yml 的 tracks：主线 default_segment + 备选
        alternatives（cost / tokens）
      - fronts/<战线>/segments/*/data.yml：situations（场景序列）+
        required_tokens（变体 token 表）
      - fronts/<战线>/segments/*/campaign_map.yml：画图坐标
      - fronts/<战线>/segments/*/unit_types.yml：段级单位升级 from→to
      - scenarios/<id>/units.yml：场景→单位名册
  [B] 全量覆盖率：有没有指向不存在场景的引用？有没有缺名册的场景？
  [C] 运行时成本：只读一个战役 / 全部战役各要多久？（回答「会不会拖慢启动」）

只读：只读游戏安装目录，不写任何文件。

本机路径是取证现场，故意不改。
"""
import io
import os
import time
from collections import Counter

import yaml
# ---- 只读守卫（2026-12-06 事故后新增）：任何涉及游戏目录的读都必须经过它 ----
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, snapshot  # noqa: E402


GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
PKGS = os.path.join(GAME, "_packages")
OUT = io.open(r"D:\MiniMax\_analysis\e171_out.txt", "w", encoding="utf-8")


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def load(p):
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return yaml.safe_load(f.read())


def campaigns():
    out = {}
    for pkg in sorted(os.listdir(PKGS)):
        cdir = os.path.join(PKGS, pkg, "data", "campaigns")
        if not os.path.isdir(cdir):
            continue
        for c in sorted(os.listdir(cdir)):
            if c.endswith(".usc"):
                out[c[:-4]] = (pkg, os.path.join(cdir, c))
    return out


def scan_fronts(root):
    """读该战役全部 fronts/ 的会议与段，返回统计与场景引用。"""
    st = Counter()
    confs = []
    segs = {}
    fdir = os.path.join(root, "fronts")
    if not os.path.isdir(fdir):
        return st, confs, segs
    for front in sorted(os.listdir(fdir)):
        cdir = os.path.join(fdir, front, "conferences")
        if os.path.isdir(cdir):
            for f in sorted(os.listdir(cdir)):
                if not f.endswith(".yml"):
                    continue
                d = load(os.path.join(cdir, f)) or {}
                tracks = d.get("tracks") or {}
                if tracks:
                    confs.append((front, f[:-4], tracks))
                    st["conferences_with_tracks"] += 1
                for tv in tracks.values():
                    tv = tv or {}
                    for a in (tv.get("alternatives") or []):
                        st["alternatives_total"] += 1
                        if a.get("cost") is not None:
                            st["alternatives_with_cost"] += 1
                        if a.get("tokens"):
                            st["alternatives_with_tokens"] += 1
        sdir = os.path.join(fdir, front, "segments")
        if os.path.isdir(sdir):
            for s in sorted(os.listdir(sdir)):
                dpath = os.path.join(sdir, s, "data.yml")
                if not os.path.isfile(dpath):
                    st["segment_without_data"] += 1
                    continue
                d = load(dpath)
                segs[(front, s)] = d
                st["segments_with_data"] += 1
                if os.path.isfile(os.path.join(sdir, s, "campaign_map.yml")):
                    st["segments_with_map"] += 1
                if os.path.isfile(os.path.join(sdir, s, "unit_types.yml")):
                    st["segments_with_unit_types"] += 1
                st["required_tokens_entries"] += len(d.get("required_tokens") or [])
    return st, confs, segs


def main():
    """⚠️ 只读守卫：跑前跑后对**游戏安装目录**做快照比对，不一致立刻中止。"""
    return guard_readonly([GAME], _main_inner)


def _main_inner():
    camps = campaigns()
    P("=" * 96)
    P("[A/B] 游戏包分支数据覆盖率（%d 个战役）" % len(camps))
    P("=" * 96)
    grand = Counter()
    for cid, (pkg, root) in sorted(camps.items()):
        st, confs, segs = scan_fronts(root)
        # 引用完整性：alternatives 指向的段是否存在
        for front, ck, tracks in confs:
            for tv in tracks.values():
                tv = tv or {}
                for a in (tv.get("alternatives") or []):
                    if a.get("segment") and (front, a["segment"]) not in segs:
                        st["alternatives_missing_segment"] += 1
        # situations 引用的场景是否在 scenarios/ 且有名册
        scen_keys = set()
        sdir = os.path.join(root, "scenarios")
        if os.path.isdir(sdir):
            scen_keys = set(os.listdir(sdir))
        for (front, sk), d in segs.items():
            for step in (d.get("situations") or []):
                for sc in (step or []):
                    st["situations_entries"] += 1
                    if sc not in scen_keys:
                        st["scenario_missing_in_pkg"] += 1
                    elif not os.path.isfile(
                            os.path.join(root, "scenarios", sc, "units.yml")):
                        st["scenario_without_roster"] += 1
        grand.update(st)
        P("")
        P("=== %-14s %-20s" % (pkg, cid))
        for k in sorted(st):
            P("   %-32s %d" % (k, st[k]))
    P("")
    P("--- TOTAL")
    for k in sorted(grand):
        P("   %-32s %d" % (k, grand[k]))

    P("")
    P("=" * 96)
    P("[C] 运行时成本（纯 YAML 解析，随包 Python 3.14 / PyYAML safe_load）")
    P("=" * 96)
    for cid in ("west", "stalingrad"):
        if cid not in camps:
            continue
        root = camps[cid][1]
        t = time.perf_counter()
        st, _, _ = scan_fronts(root)
        dt = (time.perf_counter() - t) * 1000
        P("   fronts %-12s 会议=%d 段=%d  用时 %.1f ms"
          % (cid, st["conferences_with_tracks"], st["segments_with_data"], dt))

    root = camps["west"][1]
    t = time.perf_counter()
    n = 0
    sdir = os.path.join(root, "scenarios")
    for s in os.listdir(sdir):
        p = os.path.join(sdir, s, "units.yml")
        if os.path.isfile(p):
            load(p)
            n += 1
    P("   rosters west           场景名册=%d  用时 %.1f ms"
      % (n, (time.perf_counter() - t) * 1000))

    t = time.perf_counter()
    tc = ts = 0
    for cid, (pkg, root) in camps.items():
        st, _, _ = scan_fronts(root)
        tc += st["conferences_with_tracks"]
        ts += st["segments_with_data"]
    P("   fronts 全部 %d 战役      会议=%d 段=%d  用时 %.1f ms"
      % (len(camps), tc, ts, (time.perf_counter() - t) * 1000))

    t = time.perf_counter()
    tn = 0
    for cid, (pkg, root) in camps.items():
        sdir = os.path.join(root, "scenarios")
        if not os.path.isdir(sdir):
            continue
        for s in os.listdir(sdir):
            p = os.path.join(sdir, s, "units.yml")
            if os.path.isfile(p):
                load(p)
                tn += 1
    P("   rosters 全部            场景名册=%d  用时 %.1f ms"
      % (tn, (time.perf_counter() - t) * 1000))

    OUT.close()
    print("done ->", r"D:\MiniMax\_analysis\e171_out.txt")


if __name__ == "__main__":
    main()
