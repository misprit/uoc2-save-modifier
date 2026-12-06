"""「单位后续还会登场几次」—— 战役只读数据层。

**只读**：本模块只从**存档**和**游戏包**读，一个字节都不写。

为什么有这层
------------
游戏界面上的「剩余场景」（`future_cmp_games`）来自
`Campaign._find_unit_appearances`（`lib/uoc2/state/campaign/campaign.pyc:725`），
它**只显示历史线**（沿 `default_segment` 走，永不进 `alternatives`），
且是**运行时算的**、不落盘 ⇒ 玩家看不到自己存档里的这个数字。

本模块把同一套口径做成**核心库的正式只读 API**，作为后续扩展
（分支 / 变体 / 理论最大）的地基。

口径（严格复刻游戏那个，字节码实证见研究文档 §28）
---------------------------------------------------
* 沿每条战线的 `default_segment` 链走（**永不进 `alternatives`**）；
* 排除**已通过场景**与**当前场景**；
* 只算**玩家阵营**的单位；
* 场景名册 = `units.yml` + `enroute_units.yml` + `prepositioned_assets.yml`
  （游戏 `_load_scenario_unit_ids` 的口径，`campaign_doc.py:414`）；
* 段级单位升级传播（`segments/*/unit_types.yml` 的 **int → int** 条目）——
  `from` 的出场数顺延给 `to`。

⚠️ **玩家阵营不能猜**（研究文档 §29）
   实测存档里 `player_faction`：west=**allies**，而
   **barbarossa / stalingrad / blitzkrieg = axis**（玩家打轴心国）
   ⇒ 「阵营里单位最多的就是玩家」是**错的**；
   权威来源 = 存档 `document/main.yml` 的 `player_faction`。

⚠️ **单位名册要读存档那份**
   存档 `document/units.yml`（实测 851 条）与游戏包 `<战役>.usc/units.yml`
   （846 条）**不是同一份** —— 存档里多了玩家自己带出来的单位
   ⇒ 玩家阵营判定必须用**存档那份**。

数据来源
--------
* **存档**：根 `main.yml`（`in_state.fronts` / `in_state.scenario` /
  `tokens`）、`document/main.yml`（`player_faction`）、
  `document/units.yml`（单位 id → 类型）、`games/` 目录（已通过场景）；
* **游戏包**：`<战役>.usc/fronts/<战线>/conferences/*.yml`（`tracks`）、
  `fronts/<战线>/segments/*/data.yml`（`situations`）、
  `segments/*/unit_types.yml`（单位升级）、
  `scenarios/<id>/{units,enroute_units,prepositioned_assets}.yml`（名册）；
* **`entity_types/unit_types/<type>.yml`**：单位类型的 `faction`。

**依赖**：只用标准库 + PyYAML（与核心库其余部分一致）。
"""

from __future__ import annotations

import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import yamlio

__all__ = [
    "AppearanceReport",
    "count_appearances",
    "faction_of_unit_type",
    "future_appearances",
    "player_faction_of",
    "roster_unit_ids",
    "scenarios_from_segments",
    "segment_chain",
    "unit_upgrade_pairs",
]


# ---------------------------------------------------------------- 纯逻辑

def segment_chain(tracks: Mapping[str, Mapping[str, Any]],
                   start_segment: str | None = None) -> list[str]:
    """沿 `default_segment` 链走，返回**段名序列**（不含当前段）。

    `tracks` 是「会议 id → {轨道键: {default_segment: …, alternatives: […]}}」
    （游戏包 `fronts/<战线>/conferences/*.yml` 的 `tracks`）。

    ⚠️ **轨道键 = 前一段**（游戏包实测：会议 `c_40_04` 的轨道键是
    `s_39_09_eur`，即上一场会议走到的段），值里的 `default_segment`
    才是**这一段** ⇒ 推进方式是「**在会议里按当前段查轨道 → 取
    default_segment**」。

    ⚠️ **必须先定位「轨道键含当前段」的那场会议**，再从那里往后推进
    （游戏 `get_front_future_segments` 的口径）—— **不是**从第一场会议开始。

    ⚠️ **接不上就终止**（游戏 `get_plan_segment` 返回 None ⇒ `return`
    整个生成器），**不是**跳过继续。

    * **`alternatives` 永不进链** —— 这正是游戏「只显示历史线」的机制；
    * `start_segment` = 当前段 ⇒ 链从**它之后**开始
      （当前场景由调用方单独排除）；
    * `start_segment=None` ⇒ 从第一场会议的第一条轨道开始。

    ⚠️ 本函数的正确性由 `tests/test_appearances_real.py` 用**游戏自己的
    算法**对照（blitzkrieg 存档 115/115 一致）；写错时会 0/115。
    """
    # 有序会议列表（保留插入顺序）
    ordered: list[Mapping[str, Any]] = [tm for tm in (tracks or {}).values()
                                         if tm]

    prev = start_segment
    start_idx = 0
    if prev is not None:
        # 找第一场「轨道键含当前段」的会议
        start_idx = -1
        for i, tm in enumerate(ordered):
            if prev in tm:
                start_idx = i
                break
        if start_idx < 0:
            return []

    chain: list[str] = []
    for tm in ordered[start_idx:]:
        nxt: str | None = None
        if prev is None:
            # 第一场会议：取**第一条轨道**的默认段
            for _tk, tv in tm.items():
                ds = (tv or {}).get("default_segment")
                if ds:
                    nxt = str(ds)
                    break
        else:
            tv = tm.get(prev)
            if isinstance(tv, Mapping):
                ds = tv.get("default_segment")
                if ds:
                    nxt = str(ds)
        if not nxt:
            # ⚠️ 游戏口径：**接不上就终止**（不是跳过继续）
            break
        if nxt not in chain:
            chain.append(nxt)
        prev = nxt
    return chain


def scenarios_from_segments(segments: Mapping[str, Sequence[Sequence[str]]],
                            chain: Iterable[str]) -> list[str]:
    """段 → 场景序列（按链顺序去重）。

    `segments` 是「段名 → situations 列表」，`situations` 的每一项是
    一组场景 id（游戏包里通常 1 个，**空列表**表示这一步没场景）。
    """
    out: list[str] = []
    for seg in chain:
        for step in (segments.get(seg) or ()):
            for sc in (step or ()):
                sc = str(sc)
                if sc and sc not in out:
                    out.append(sc)
    return out


def roster_unit_ids(units: Iterable[Any] | None,
                    enroute: Iterable[Any] | None,
                    assets: Iterable[Any] | None) -> set[int]:
    """场景名册里的单位 id 集合（游戏 `_load_scenario_unit_ids` 的口径）。

    三个来源：
    * `units.yml` —— 条目自己的 `id`；
    * `enroute_units.yml` —— 条目的 `unit.id`；
    * `prepositioned_assets.yml` —— 条目的 `unit.id`。

    坏条目（不是字典 / 缺字段）**跳过**，不让整个名册崩掉。
    """
    out: set[int] = set()
    for u in (units or ()):
        if isinstance(u, Mapping) and u.get("id") is not None:
            out.add(int(u["id"]))
    for src in (enroute, assets):
        for e in (src or ()):
            if not isinstance(e, Mapping):
                continue
            uu = e.get("unit")
            if isinstance(uu, Mapping) and uu.get("id") is not None:
                out.add(int(uu["id"]))
    return out


def unit_upgrade_pairs(mapping: Mapping[Any, Any] | None) -> list[tuple[int, int]]:
    """段级 `unit_types.yml` 的升级边（**只认 int → int**）。

    ⚠️ 游戏字节码（`segments.pyc:272`）：`from` 与 `to` **都必须是 int**
    ⇒ `ger_inf_39: ger_inf_40` 这种**字符串键不参与**。
    """
    out: list[tuple[int, int]] = []
    for frm, to in (mapping or {}).items():
        if isinstance(frm, int) and isinstance(to, int):
            out.append((frm, to))
    return out


def count_appearances(scenario_units: Mapping[str, Iterable[int]],
                      player_ids: Iterable[int],
                      upgrade_pairs: Iterable[tuple[int, int]] = ()
                      ) -> dict[int, int]:
    """每个玩家单位「后续还会登场几次」。

    * `scenario_units` = 「场景 id → 该场景名册里的单位 id 集合」；
    * `player_ids` = 玩家阵营的单位 id 集合；
    * `upgrade_pairs` = 段级升级边 ⇒ `from` 的出场数**顺延**给 `to`。

    ⚠️ **重复的升级对要去重**（游戏用 `add_to_unit[from].add(to)` ⇒ set）
    —— 同一个 `(from, to)` 在多个段里出现时只算一次。
    实测（blitzkrieg 存档）：不去重会多算（234/238），去重后全对。

    ⚠️ 升级传播用的是**传播前**的副本（游戏 `copy_d = dict(d)`）
    ⇒ 不会级联放大。
    """
    player = set(player_ids or ())
    counts: dict[int, int] = {}
    for _sc, ids in (scenario_units or {}).items():
        for uid in (ids or ()):
            if uid in player:
                counts[uid] = counts.get(uid, 0) + 1
    if upgrade_pairs:
        # ⚠️ set 去重（游戏口径）
        uniq = set(tuple(p) for p in upgrade_pairs)
        copy_d = dict(counts)
        for frm, to in uniq:
            counts[frm] = counts.get(frm, 0) + copy_d.get(to, 0)
    return counts


def player_faction_of(document_main: Mapping[str, Any] | None) -> str | None:
    """玩家阵营（存档 `document/main.yml` 的 `player_faction`）。

    ⚠️ **不能猜** —— 实测 barbarossa/stalingrad/blitzkrieg 的玩家是 **axis**。
    """
    if not document_main:
        return None
    v = document_main.get("player_faction")
    return str(v) if v else None


def faction_of_unit_type(type_key: Any,
                          type_table: Mapping[str, Any]) -> str | None:
    """单位类型的阵营。

    `type_table` 是「类型 → 该类型的完整 YAML」或「类型 → 阵营字符串」
    两种形态都可以：

    * `{"us_inf_42": {"faction": "allies", ...}}` —— 读 `faction` 字段；
    * `{"us_inf_42": "allies"}` —— 直接就是阵营。

    查不到 ⇒ `None`。
    """
    if not type_key:
        return None
    d = type_table.get(str(type_key))
    if d is None:
        return None
    if isinstance(d, Mapping):
        v = d.get("faction")
        return str(v) if v else None
    return str(d) if d else None


# ---------------------------------------------------------------- 报告

@dataclass(frozen=True)
class AppearanceReport:
    """「单位后续还会登场几次」的结果。"""

    campaign_id: str | None = None
    player_faction: str | None = None
    current_scenario: str | None = None
    #: 单位 id → 后续还会登场几次
    counts: Mapping[int, int] = field(default_factory=dict)
    #: 未来场景（按推进顺序）
    scenarios: Sequence[str] = ()

    def count_of(self, unit_id: int) -> int:
        """某个单位后续还会登场几次（没有 ⇒ 0）。"""
        return int(self.counts.get(int(unit_id), 0))

    def top(self, limit: int = 20) -> list[tuple[int, int]]:
        """出场次数最多的前 N 个单位（次数降序、同次数按 id 升序）。"""
        return sorted(self.counts.items(),
                      key=lambda kv: (-kv[1], kv[0]))[:limit]


# ---------------------------------------------------------------- 读取层

def _load_yaml(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        raw = io.open(path, "rb").read()
    except OSError:
        return None
    try:
        return yamlio.load(raw)
    except Exception:
        return None


def _package_dirs(paths) -> list[Path]:
    """全部包目录（用户包在前，与游戏同序）。"""
    try:
        return list(paths.packages())
    except Exception:
        return []


def _find_campaign_dir(paths, campaign_id: str) -> Path | None:
    """战役包目录（`<包>/data/campaigns/<战役>.usc/`）。"""
    for pkg in _package_dirs(paths):
        d = pkg / "data" / "campaigns" / (campaign_id + ".usc")
        if d.is_dir():
            return d
    return None


def _unit_type_table(paths) -> dict[str, Any]:
    """`entity_types/unit_types/*.yml` → {type: {...}}。

    ⚠️ **同名文件的优先级与游戏一致**（用户包在前，先到先得）。
    """
    out: dict[str, Any] = {}
    for pkg in _package_dirs(paths):
        d = pkg / "data" / "entity_types" / "unit_types"
        if not d.is_dir():
            continue
        try:
            files = sorted(p for p in d.iterdir() if p.is_file()
                           and p.suffix == ".yml")
        except OSError:
            continue
        for p in files:
            key = p.stem
            if key in out:
                continue
            v = _load_yaml(p)
            if isinstance(v, Mapping):
                out[key] = v
    return out


def _front_tracks(campaign_dir: Path, front: str) -> dict:
    """某条战线的会议 → 轨道图（`conferences/*.yml` 的 `tracks`）。"""
    cdir = campaign_dir / "fronts" / front / "conferences"
    out: dict[str, Any] = {}
    if not cdir.is_dir():
        return out
    try:
        files = sorted(p for p in cdir.iterdir()
                       if p.is_file() and p.suffix == ".yml")
    except OSError:
        return out
    for p in files:
        d = _load_yaml(p)
        if isinstance(d, Mapping) and d.get("tracks"):
            out[p.stem] = d["tracks"]
    return out


def _front_segments(campaign_dir: Path, front: str) -> dict[str, list]:
    """某条战线的段 → situations（`segments/*/data.yml`）。"""
    out: dict[str, list] = {}
    sdir = campaign_dir / "fronts" / front / "segments"
    if not sdir.is_dir():
        return out
    try:
        segs = sorted(p for p in sdir.iterdir() if p.is_dir())
    except OSError:
        return out
    for s in segs:
        d = _load_yaml(s / "data.yml")
        if isinstance(d, Mapping):
            out[s.name] = list(d.get("situations") or [])
    return out


def _front_upgrades(campaign_dir: Path, front: str) -> dict[int, int]:
    """某条战线的段级单位升级（`segments/*/unit_types.yml`）。"""
    out: dict[int, int] = {}
    sdir = campaign_dir / "fronts" / front / "segments"
    if not sdir.is_dir():
        return out
    try:
        segs = sorted(p for p in sdir.iterdir() if p.is_dir())
    except OSError:
        return out
    for s in segs:
        m = _load_yaml(s / "unit_types.yml")
        if isinstance(m, Mapping):
            for frm, to in unit_upgrade_pairs(m):
                out.setdefault(frm, to)
    return out


def _scenario_roster_ids(campaign_dir: Path, scenario_id: str) -> set[int]:
    """场景名册的单位 id（三个文件）。"""
    sd = campaign_dir / "scenarios" / scenario_id
    if not sd.is_dir():
        return set()
    return roster_unit_ids(
        _load_yaml(sd / "units.yml") or [],
        _load_yaml(sd / "enroute_units.yml") or [],
        _load_yaml(sd / "prepositioned_assets.yml") or [],
    )


# ---------------------------------------------------------------- 顶层 API

def future_appearances(save, paths=None, data=None) -> AppearanceReport:
    """算出「每个玩家单位后续还会登场几次」。

    参数
    ----
    save  : `save_modifier_core.Save`（或任何有 `root_main()` /
            `root_yaml()` 的对象）—— **只读**；
    paths : 路径集合；不给就自动探测；
    data  : 已有的 `CampaignData`（避免重复探测）。

    返回 `AppearanceReport`。**缺游戏包 / 缺存档字段都降级，不抛异常**。
    """
    from . import campaigns as camp_mod
    from .paths import CorePaths

    paths = paths or CorePaths.discover()
    data = data or camp_mod.CampaignData(paths)

    # ---- 存档侧 ----
    main: Mapping[str, Any] = {}
    try:
        main = save.root_main() or {}
    except Exception:
        main = {}
    in_state = main.get("in_state") or {}
    if not isinstance(in_state, Mapping):
        in_state = {}

    campaign_id = str(main.get("campaign_id") or "") or None
    current_scenario = in_state.get("scenario") or None
    fronts_state = in_state.get("fronts") or {}
    if not isinstance(fronts_state, Mapping):
        fronts_state = {}

    doc_main = _save_document_main(save)
    player_faction = player_faction_of(doc_main)

    # 已通过场景 = 存档 `games/` 目录名
    passed: set[str] = set(_save_game_dirs(save))

    if not campaign_id:
        return AppearanceReport(campaign_id=None,
                                player_faction=player_faction,
                                current_scenario=current_scenario)

    campaign_dir = _find_campaign_dir(paths, campaign_id)
    if campaign_dir is None:
        return AppearanceReport(campaign_id=campaign_id,
                                player_faction=player_faction,
                                current_scenario=current_scenario)

    # 玩家阵营的单位（**用存档那份 document/units.yml**）
    type_table = _unit_type_table(paths)
    player_ids = _player_unit_ids(save, type_table, player_faction)

    scenario_units: dict[str, set[int]] = {}
    scenario_order: list[str] = []
    upgrade_pairs: list[tuple[int, int]] = []
    seen_upgrade: set[tuple[int, int]] = set()

    for front, fdata in fronts_state.items():
        if not isinstance(fdata, Mapping):
            continue
        cur_segment = fdata.get("segment") or None
        tracks = _front_tracks(campaign_dir, str(front))
        segments = _front_segments(campaign_dir, str(front))

        # ⚠️ 游戏的未来场景 = **当前段的全部场景** + 未来段的场景
        #    （`front.get_front_current_and_future_scenarios`：当前段用
        #      `segment.get_all_scenarios()` 取**全部** situations，
        #      不只取当前位置之后的）⇒ 当前段**也要**进链。
        chain: list[str] = []
        if cur_segment:
            chain.append(str(cur_segment))
        for seg in segment_chain(tracks, start_segment=str(cur_segment)
                                 if cur_segment else None):
            if seg not in chain:
                chain.append(seg)

        # 段级升级（**只取未来段** —— 游戏 `get_front_future_segments`
        # 不含当前段）
        future_only = [s for s in chain if s != cur_segment]
        for seg in future_only:
            for frm, to in _front_upgrades(campaign_dir, str(front)).items():
                if (frm, to) not in seen_upgrade:
                    seen_upgrade.add((frm, to))
                    upgrade_pairs.append((frm, to))

        for sc in scenarios_from_segments(segments, chain):
            if sc in passed or sc == current_scenario:
                continue
            if sc not in scenario_units:
                scenario_units[sc] = _scenario_roster_ids(campaign_dir, sc)
                scenario_order.append(sc)

    counts = count_appearances(scenario_units, player_ids, upgrade_pairs)
    return AppearanceReport(campaign_id=campaign_id,
                            player_faction=player_faction,
                            current_scenario=current_scenario,
                            counts=counts,
                            scenarios=scenario_order)


# ---- 存档读取的小helper（对 Save 与测试替身都友好）----

def _save_document_main(save) -> Mapping[str, Any]:
    """存档的 `document/main.yml`（玩家阵营在里头）。"""
    getter = getattr(save, "read_yaml", None)
    if callable(getter):
        try:
            d = getter("document/main.yml")
            if isinstance(d, Mapping):
                return d
        except Exception:
            pass
    return {}


def _save_game_dirs(save) -> list[str]:
    """存档里 `games/<场景>/` 的目录名（= 已通过场景）。"""
    names = getattr(save, "list_names", None)
    if callable(names):
        try:
            out = []
            for n in names():
                parts = str(n).split("/")
                if len(parts) >= 2 and parts[0] == "games" and parts[1]:
                    if parts[1] not in out:
                        out.append(parts[1])
            return out
        except Exception:
            return []
    return []


def _player_unit_ids(save, type_table: Mapping[str, Any],
                     player_faction: str | None) -> set[int]:
    """玩家阵营的单位 id 集合。

    ⚠️ 用**存档的 `document/units.yml`**（实测 851 条）而不是游戏包的
    `<战役>.usc/units.yml`（846 条）—— 存档里多了玩家带出来的单位。
    """
    if not player_faction:
        return set()
    units = _save_document_units(save)
    if units is None:
        return set()
    out = set()
    for u in units:
        if not isinstance(u, Mapping):
            continue
        uid = u.get("id")
        if uid is None:
            continue
        if faction_of_unit_type(u.get("type"), type_table) == player_faction:
            out.add(int(uid))
    return out


def _save_document_units(save) -> list | None:
    getter = getattr(save, "read_yaml", None)
    if callable(getter):
        try:
            d = getter("document/units.yml")
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return None
