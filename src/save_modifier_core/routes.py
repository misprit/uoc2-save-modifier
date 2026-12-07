# -*- coding: utf-8 -*-
"""路线路图（**玩家指定路线**）—— 纯逻辑层。

背景与口径（用户 2026-12-06 拍板）
--------------------------------
* 早期方案是「程序自动猜分支路线」，无游戏真值、争议多；改为**玩家在修改器里
  指定路线**：把所有潜在路线呈现为路线路图，玩家点想要的**终点**，倒推出整条
  路线；同一终点有多个前驱时，在**分叉处二选一**。
* **不写回存档**，只用于统计；
* 允许选**当前不可选**的路线，但图上**标红**（并给出原因）；
* 逐战线各选一条；跨战线门槛只做提示。

轨道图的数据形状（与 `appearances.segment_chain` / `reachable_segments` 同源）
--------------------------------------------------------------------
``tracks = {会议名: {轨道键(前一段): {default_segment, alternatives}}}``

* 轨道键 = **前一段**；值里的 `default_segment` / `alternatives[].segment` 是
  **这一场会议之后**要走的段；
* 推进必须**逐会议连续**：某个前段在下一场会议里没有轨道 ⇒ 那条路终止
  （游戏 `get_plan_segment` 返回 None ⇒ 生成器 `return`）。

⚠️ 本模块**只读**：不写存档、不构造任何游戏序列化对象。
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from . import appearances as _ap

__all__ = [
    "REASON_NOT_OFFERED",
    "REASON_SEGMENT",
    "REASON_TOKEN",
    "front_route_graphs",
    "route_graph",
    "route_to",
    "route_segments",
]

#: 分支不可选的原因（token / segment 与 `appearances` 共用同一套常量）
REASON_TOKEN = _ap.ALT_REASON_TOKEN      # token 门槛不过（持有/理论都不满足）
REASON_SEGMENT = _ap.ALT_REASON_SEGMENT  # `['__segment', 段名]` 门槛不过
#: 同轨有更靠后的可选免费分支 ⇒ 游戏只提供最后一个，这个不提供
REASON_NOT_OFFERED = "not_offered"


def _alt_cost(alt: Mapping[str, Any]) -> int:
    """分支成本（读不到 ⇒ 当付费处理：只有显式 `0` 才算免费）。"""
    v = alt.get("cost")
    try:
        return int(v)
    except (TypeError, ValueError):
        return 1


def _alt_token_pairs(alt: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """分支 `tokens` 里的 `(来源, token)` 对（坏条目跳过）。"""
    out: list[tuple[str, str]] = []
    for t in (alt.get("tokens") or ()):
        try:
            src, tok = t
        except (TypeError, ValueError):
            continue
        out.append((str(src), str(tok)))
    return tuple(out)


def _ordered_conferences(tracks: Mapping[str, Mapping[str, Any]]
                         ) -> list[tuple[str, Mapping[str, Any]]]:
    return [(str(name), tm) for name, tm in (tracks or {}).items() if tm]


def _track_of(tm: Mapping[str, Any], prev: str | None) -> Any:
    """会议里「前一段 = prev」的轨道；`prev is None` ⇒ 第一条轨道。"""
    if prev is None:
        return next(iter(tm.values()), None)
    return tm.get(prev)


def route_graph(tracks: Mapping[str, Mapping[str, Any]],
                start_segment: str | None = None,
                *,
                gate: Callable[[Mapping[str, Any]], str | None] | None = None,
                ) -> dict[str, Any]:
    """把轨道图展开成「节点 = 段、边 = 一次推进」的**有向分层图**。

    `gate(alt) -> str | None`：判定一个分支能不能选 —— 返回 `None` = 可选，
    否则返回**原因**（`REASON_*`）。`gate=None` ⇒ 全部可选（上界）。

    ⚠️ **不可选的分支也保留在图上**（`available=False` + `reason`）——
       用户口径是「允许选当前不可选的路线，但图上标红」。

    返回
    ----
    ``{"start", "conferences", "nodes", "edges"}``；`edges` 的每一项是
    ``{"conference", "conf_index", "from", "to", "kind", "cost", "tokens",
    "available", "reason"}``，`kind` ∈ ``default`` / ``free`` / ``paid``。
    """
    ordered = _ordered_conferences(tracks)
    nodes: list[str] = []
    edges: list[dict[str, Any]] = []

    if start_segment is None:
        start_idx = 0
    else:
        start_idx = -1
        for i, (_name, tm) in enumerate(ordered):
            if str(start_segment) in tm:
                start_idx = i
                break
        if start_idx < 0:
            return {"start": (str(start_segment) if start_segment is not None
                              else None),
                    "conferences": [n for n, _tm in ordered],
                    "nodes": [], "edges": []}

    def _add_node(seg: str) -> None:
        if seg not in nodes:
            nodes.append(seg)

    if start_segment is not None:
        _add_node(str(start_segment))

    frontier: list[str | None] = [start_segment]
    for ci in range(start_idx, len(ordered)):
        name, tm = ordered[ci]
        nxt: list[str] = []
        for prev in frontier:
            data = _track_of(tm, prev)
            if not isinstance(data, Mapping):
                continue
            frm = None if prev is None else str(prev)

            default = data.get("default_segment")
            if default:
                to = str(default)
                edges.append({
                    "conference": name, "conf_index": ci,
                    "from": frm, "to": to, "kind": "default",
                    "cost": 0, "tokens": (), "available": True,
                    "reason": None,
                })
                _add_node(to)
                nxt.append(to)

            free_ok: list[Mapping[str, Any]] = []
            for alt in (data.get("alternatives") or []):
                if not isinstance(alt, Mapping):
                    continue
                seg = alt.get("segment")
                if not seg:
                    continue
                to = str(seg)
                reason = gate(alt) if gate is not None else None
                cost = _alt_cost(alt)
                if cost == 0 and reason is None:
                    free_ok.append(alt)
                edges.append({
                    "conference": name, "conf_index": ci,
                    "from": frm, "to": to,
                    "kind": "free" if cost == 0 else "paid",
                    "cost": cost, "tokens": _alt_token_pairs(alt),
                    "available": reason is None, "reason": reason,
                })
                _add_node(to)
                nxt.append(to)

            # ⚠️ 游戏 `get_front_plans` 的循环**不 break** ⇒ 同轨多个可选免费分支
            #    只有**最后一个**被提供（返回值里只有一个默认计划）。
            if len(free_ok) > 1:
                for alt in free_ok[:-1]:
                    seg = str(alt.get("segment"))
                    for e in edges:
                        if (e["from"] == frm and e["to"] == seg
                                and e["conference"] == name
                                and e["kind"] == "free"):
                            e["available"] = False
                            e["reason"] = REASON_NOT_OFFERED
                            break

        if not nxt:
            break
        frontier = list(dict.fromkeys(nxt))

    return {"start": (str(start_segment) if start_segment is not None else None),
            "conferences": [n for n, _tm in ordered],
            "nodes": nodes, "edges": edges}


def _fork_key(segment: str, conf_index: int) -> str:
    """分叉的稳定标识：``<段名>@<会议序号>``。"""
    return "%s@%d" % (segment, conf_index)


def _all_paths(graph: Mapping[str, Any], target: str) -> list[list[dict]]:
    """从起点到 `target` 的**全部**路线（按会议逐层推进，会议序号严格 +1）。"""
    edges = [dict(e) for e in (graph.get("edges") or ())]
    start = graph.get("start")
    if not edges:
        return []
    adj: dict[tuple[Any, int], list[dict]] = {}
    for e in edges:
        adj.setdefault((e["from"], e["conf_index"]), []).append(e)
    start_ci = min((e["conf_index"] for e in edges if e["from"] == start),
                   default=None)
    if start_ci is None:
        return []

    out: list[list[dict]] = []

    def _walk(node: Any, ci: int, acc: list[dict]) -> None:
        for e in adj.get((node, ci), ()):
            acc2 = acc + [e]
            if e["to"] == target:
                out.append(acc2)
                continue          # 路线到终点为止
            _walk(e["to"], ci + 1, acc2)

    _walk(start, start_ci, [])
    return out


def route_to(graph: Mapping[str, Any],
             target: str,
             choices: Mapping[str, str] | None = None,
             ) -> dict[str, Any]:
    """从**终点倒推**出整条路线（同一终点多前驱时在分叉处二选一）。

    `choices` = ``{分叉 key: 选中的前段}``；分叉 key 见返回的
    ``pending["key"]``（``"<段名>@<会议序号>"``）。

    返回
    ----
    ``{"target", "route", "edges", "pending", "complete", "error"}``

    * 唯一路线 ⇒ `complete=True`，`route` = 从起点到终点的段序列，
      `edges` 与 `route[1:]` 一一对应；
    * 还有分叉没选 ⇒ `pending` = ``{"segment", "key", "candidates"}``
      （`candidates` 是进入该段的候选边，按 `from` 去重），`complete=False`；
    * `error` ∈ ``None`` / ``"unknown_target"`` / ``"unreachable"`` /
      ``"bad_choice"``。
    """
    nodes = list(graph.get("nodes") or ())
    start = graph.get("start")
    target = str(target)

    def _fail(err: str) -> dict[str, Any]:
        return {"target": target, "route": [], "edges": [], "pending": None,
                "complete": False, "error": err}

    if target not in nodes:
        return _fail("unknown_target")
    if start is not None and target == str(start):
        return {"target": target, "route": [str(start)], "edges": [],
                "pending": None, "complete": True, "error": None}

    paths = _all_paths(graph, target)
    if not paths:
        return _fail("unreachable")

    # 先按已给的选择过滤
    for key, picked in (choices or {}).items():
        seg, _, ci = str(key).rpartition("@")
        try:
            ci_i = int(ci)
        except ValueError:
            return _fail("bad_choice")
        kept = [p for p in paths
                if any(e["to"] == seg and e["conf_index"] == ci_i
                       and str(e["from"]) == str(picked) for e in p)]
        if not kept:
            return _fail("bad_choice")
        paths = kept

    if len(paths) == 1:
        chosen = paths[0]
        route: list[str] = []
        if start is not None:
            route.append(str(start))
        for e in chosen:
            route.append(str(e["to"]))
        return {"target": target, "route": route, "edges": chosen,
                "pending": None, "complete": True, "error": None}

    # 找**离终点最近**（会议序号最大）的未决分叉
    forks: dict[tuple[str, int], dict[str, dict]] = {}
    for p in paths:
        for e in p:
            forks.setdefault((e["to"], e["conf_index"]), {})[str(e["from"])] = e
    undecided = [(seg, ci) for (seg, ci), cands in forks.items()
                 if len(cands) > 1
                 and str((choices or {}).get(_fork_key(seg, ci))) not in cands]
    if not undecided:
        # 选择互相冲突或没覆盖到 ⇒ 交给调用方重新给
        undecided = [(seg, ci) for (seg, ci), cands in forks.items()
                     if len(cands) > 1]
    if not undecided:
        return _fail("unreachable")
    seg, ci = max(undecided, key=lambda t: t[1])
    cands = forks[(seg, ci)]
    return {"target": target, "route": [], "edges": [],
            "pending": {"segment": seg, "key": _fork_key(seg, ci),
                        "candidates": [dict(cands[k]) for k in sorted(cands)]},
            "complete": False, "error": None}


def route_segments(route: Mapping[str, Any]) -> list[str]:
    """路线上**起点之后**的段序列（统计用；起点本身由调用方单独处理）。"""
    r = list(route.get("route") or ())
    return r[1:] if r else []


def start_has_next_conference(tracks: Mapping[str, Mapping[str, Any]],
                              start: Any) -> bool:
    """`start` 是不是某场会议的**前一段**（= 它后面还有会议要打）。"""
    if start is None:
        return False
    for _name, tm in _ordered_conferences(tracks):
        if str(start) in tm:
            return True
    return False


def front_graph(tracks: Mapping[str, Mapping[str, Any]],
                start: Any,
                *,
                gate: Callable[[Mapping[str, Any]], str | None] | None = None,
                ) -> dict[str, Any]:
    """一条战线的路线路图。

    ⚠️ 起点后面**没有会议**（战役打到终点 / 正在打最后一场）时 `route_graph` 会返回
    **空图**（起点不在任何会议的轨道键里）⇒ 这里改成画**整条战线**（从第一场会议起）
    并标 `full=True`；调用方据此把已经打过的段标成「过去」（灰底、不可点）。
    用户 2026-12-07 口径：「全部战役都打完的完结存档你也应该能显示出来路线图」。
    """
    g = route_graph(tracks, start, gate=gate)
    if (start is not None and not g.get("nodes")
            and not start_has_next_conference(tracks, start)):
        g = route_graph(tracks, None, gate=gate)
        g["full"] = True
        g["start_missing"] = str(start)
    return g


def future_nodes(graph: Mapping[str, Any], now: Any) -> set[str]:
    """从 `now` 出发沿边能到的节点（**含 `now` 自己**）—— 其余都是已经过去的。"""
    out: set[str] = set()
    if now is None:
        return out
    now = str(now)
    adj: dict[Any, list[str]] = {}
    for e in (graph.get("edges") or ()):
        frm = e.get("from")
        adj.setdefault(None if frm is None else str(frm), []).append(str(e.get("to")))
    out.add(now)
    stack = [now]
    while stack:
        cur = stack.pop()
        for to in adj.get(cur, ()):
            if to not in out:
                out.add(to)
                stack.append(to)
    return out


# ---------------------------------------------------------------- 存档层

def front_route_graphs(save, *,
                       theoretical: bool = False,
                       paths=None,
                       data=None,
                       ) -> dict[str, dict[str, Any]]:
    """**每条战线一张路线路图**（节点 = 段、边 = 一次推进，含不可选原因）。

    * 轨道图**存档优先**（`document/fronts/<战线>/conferences/`），游戏包回落；
    * 起点 = 该战线 `played_segments[-1]`，没有则用 `segment`，都没有则 `None`
      （= 战役刚开始，从第一场会议的第一条轨道起）；
    * 分支可选性走 `appearances._alt_gate`（与扩展口径同一套门槛）；
    * ⚠️ `['__segment', 段名]` 门槛可能指向**别的战线**的段 ⇒ 用**定点迭代**
      求「现实已打/正停在的段 ∪ 各战线图上的段」当门槛（最多 4 轮）。

    `theoretical=True` ⇒ token 门槛按理论最大（未打完的场景的 token 也算）。

    返回 ``{战线名: 图}``；图比 `route_graph` 多一个 ``"front"`` 键。
    **只读**：不写存档、不构造游戏序列化对象。
    """
    from . import campaigns as camp_mod
    from .paths import CorePaths

    paths = paths or CorePaths.discover()
    data = data or camp_mod.CampaignData(paths)

    try:
        main = save.root_main() or {}
    except Exception:
        main = {}
    in_state = main.get("in_state") or {}
    if not isinstance(in_state, Mapping):
        in_state = {}
    fronts = in_state.get("fronts") or {}
    if not isinstance(fronts, Mapping):
        fronts = {}

    campaign_id = str(main.get("campaign_id") or "") or None
    current_scenario = in_state.get("scenario") or None
    if not campaign_id:
        return {}
    campaign_dir = _ap._find_campaign_dir(paths, campaign_id)
    if campaign_dir is None:
        return {}

    player_tokens: list[tuple[str, str]] = []
    for pair in (main.get("tokens") or ()):
        try:
            src, tok = pair
        except (TypeError, ValueError):
            continue
        player_tokens.append((str(src), str(tok)))
    passed = set(_ap._save_game_dirs(save))

    # 现实里「已打过 / 正停在」的段
    reality: set[str] = set()
    tracks_of: dict[str, dict] = {}
    start_of: dict[str, str | None] = {}
    for front, fd in fronts.items():
        if not isinstance(fd, Mapping):
            continue
        name = str(front)
        if fd.get("segment"):
            reality.add(str(fd["segment"]))
        for seg in (fd.get("played_segments") or ()):
            reality.add(str(seg))
        tracks_of[name] = (_ap._save_front_tracks(save, name)
                           or _ap._front_tracks(campaign_dir, name))
        played = fd.get("played_segments") or []
        cur = fd.get("segment") or None
        start_of[name] = (str(played[-1]) if played
                          else (str(cur) if cur else None))

    def _mk_gate(gate_segments):
        def _gate(alt):
            return _ap._alt_gate(alt,
                                 player_tokens=player_tokens,
                                 current_scenario=current_scenario,
                                 passed=passed,
                                 segment_gate=gate_segments,
                                 theoretical=theoretical)
        return _gate

    gate_segments: set[str] = set(reality)
    graphs: dict[str, dict[str, Any]] = {}
    for _round in range(4):
        graphs = {}
        for name, tracks in tracks_of.items():
            g = route_graph(tracks, start_of[name],
                            gate=_mk_gate(gate_segments))
            g["front"] = name
            graphs[name] = g
        new_gate = set(reality)
        for g in graphs.values():
            new_gate.update(g["nodes"])
        if new_gate == gate_segments:
            break
        gate_segments = new_gate

    # 战役打到终点：起点后面没有会议 ⇒ 上面得到的是空图 ⇒ 补一张**整条战线**的图。
    # ⚠️ 放在定点迭代**之后**：整图的节点不参与门槛计算，免得把别的战线的可选性搅乱。
    for name, tracks in tracks_of.items():
        g = graphs.get(name) or {}
        if start_of.get(name) is not None and not g.get("nodes"):
            full = front_graph(tracks, start_of[name],
                               gate=_mk_gate(gate_segments))
            full["front"] = name
            graphs[name] = full
    return graphs
