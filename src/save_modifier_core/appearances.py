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
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import yamlio

__all__ = [
    "ALT_REASON_SEGMENT",
    "ALT_REASON_TOKEN",
    "AppearanceReport",
    "alt_available",
    "branch_segments",
    "reachable_segments",
    "count_appearances",
    "faction_of_unit_type",
    "future_appearances",
    "player_faction_of",
    "roster_unit_ids",
    "scenario_roster_ids",
    "scenarios_from_segments",
    "segment_chain",
    "chain_upgrade_pairs",
    "select_variant",
    "tokens_list_2_dict",
    "unit_upgrade_pairs",
    "variant_roster_ids",
    "variant_roster_unit_ids",
    "variant_roster_ids_from_save",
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


def chain_upgrade_pairs(segment_unit_types: Mapping[str, Mapping[Any, Any] | None],
                        chain: Iterable[str]) -> list[tuple[int, int]]:
    """路线上**各段自己**的 int→int 升级对（去重、按路线顺序）。

    游戏真值口径（`Campaign._find_unit_appearances`，`campaign.py:736-739`）：
      * 只遍历 `front.get_front_future_segments(front_data)` 里**每一段自己**的
        `get_unit_upgrades()` —— 不含当前段，也不含路线外的段；
      * `add_to_unit[from].add(to)` 是 **set** ⇒ 同一个 `(from, to)` 在多个段
        出现只算一次；
      * 但**同一个 `from` 映射到多个不同 `to`** 时，每个 `to` 都要算。

    ⚠️ 旧实现取的是**整条战线所有段**的升级对、且用 `setdefault` 只留第一个
    `to` ⇒ 2026-12-06 实测在 blitzkrieg 存档上与游戏差 4 个单位
    （41/42/43/44 游戏完全没有，我们多出来）。
    """
    out: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    table = segment_unit_types or {}
    for seg in (chain or ()):
        for pair in unit_upgrade_pairs(table.get(seg)):
            if pair not in seen:
                seen.add(pair)
                out.append(pair)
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


def branch_segments(tracks: Mapping[str, Mapping[str, Any]],
                    start_segment: str | None = None) -> list[str]:
    """沿**分支**（`alternatives`）走出来的段名序列（扩展口径用）。

    `tracks` 的结构同 `segment_chain`（轨道键 = 前一段）。

    ⚠️ 分支的推进规则与主线**不同**：
    主线走 `tracks[prev].default_segment`；
    分支走 `tracks[prev].alternatives[i].segment` —— 而 `alternatives`
    是**付费分支**（`cost` 50 声望等）。

    本函数按「**每个轨道的所有 alternatives**」收集段名（去重、保持出现顺序），
    **不判断可达性**（成本/完整付费链的判定是步骤 2 的后续工作）——
    ⇒ 它给出的是「**所有可能的分支段**」这个**上界**。

    ⚠️ 口径提醒（§27 口径⑥）：**成本不作为门槛** ⇒ 所有分支都算可能；
       口径⑤「有效走法 = 完整付费链」⇒ 一条分支链若中间缺一环，
       它的**后续**就不该算 —— 这一层留待步骤 2 的后续小步实现。
    """
    out: list[str] = []
    for _conf, track_map in (tracks or {}).items():
        for _tk, tv in (track_map or {}).items():
            for alt in ((tv or {}).get("alternatives") or []):
                seg = (alt or {}).get("segment")
                if seg and seg not in out:
                    out.append(str(seg))
    return out


#: 分支不可选的原因（路线路图 `routes` 用它给标红的边写原因）
ALT_REASON_TOKEN = "token"      # token 门槛不过（持有 / 理论都不满足）
ALT_REASON_SEGMENT = "segment"  # `['__segment', 段名]` 门槛不过


def _alt_token_pairs(alt: Mapping[str, Any]) -> list[tuple[str, str]]:
    """分支 `tokens` 里的 `(来源, token)` 对（坏条目跳过）。"""
    out: list[tuple[str, str]] = []
    for t in (alt.get("tokens") or ()):
        try:
            src, tok = t
        except (TypeError, ValueError):
            continue
        out.append((str(src), str(tok)))
    return out


def _alt_cost(alt: Mapping[str, Any]) -> int:
    """分支成本（读不到 ⇒ 当付费处理：只有显式 `0` 才算免费）。"""
    v = alt.get("cost")
    try:
        return int(v)
    except (TypeError, ValueError):
        return 1


def alt_available(alt: Mapping[str, Any],
                  *,
                  player_tokens: Iterable[Any] = (),
                  current_scenario: str | None = None,
                  passed: Iterable[str] = (),
                  segment_gate: Iterable[str] = (),
                  theoretical: bool = False) -> bool:
    """一个分支（`alternatives[i]`）**能不能选**（口径⑤⑥）。

    规则来源（游戏字节码）：
      * `Campaign._has_tokens`（`campaign.py:548-549`）=
        `any(t in self.tokens for t in alt.tokens) or self._has_segment_token(alt)`
        ⇒ **任一** token 命中即可（不是全部）；
      * `Campaign._has_or_can_have_tokens`（`campaign.py:551-554`）=
        持有 **或** `t[0] == in_state.scenario` **或** `t[0] not in saved_games`
        ⇒ 「还没打完的场景的 token 算可能拿到」—— 这就是口径③ 的理论最大；
      * `Campaign._has_segment_token`（`campaign.py:541-546`）=
        某个战线的 `segment` 或 `played_segments` 命中
        `tokens` 里 `['__segment', 段名]` 的段。

    ⚠️ **成本不作为门槛**（口径⑥）：这里**不读钱包、不判 prestige**
    —— 50 声望的付费分支只要 token 过关就算可选。

    ⚠️ **`__segment` 门槛在理论口径下也不自动放行**：
      游戏的 `_has_or_can_have_tokens` 里 `t[0] not in saved_games` 对
      `'__segment'` 恒为真（它不是场景名）⇒ 那是**列表展示**的副作用；
      真正决定能不能选的是会议上的 `ApprovePlan.can_perform`，
      它用的是**严格**的 `_has_tokens`。我们按**严格**那份走：
      `__segment` 必须由 `segment_gate`（现实已打/正停在的段 ∪ 可达段）满足。
    """
    return _alt_gate(alt,
                     player_tokens=player_tokens,
                     current_scenario=current_scenario,
                     passed=passed,
                     segment_gate=segment_gate,
                     theoretical=theoretical) is None


def _alt_gate(alt: Mapping[str, Any],
              *,
              player_tokens: Iterable[Any] = (),
              current_scenario: str | None = None,
              passed: Iterable[str] = (),
              segment_gate: Iterable[str] = (),
              theoretical: bool = False) -> str | None:
    """同 `alt_available`，但返回**不可选的原因**（可选 ⇒ `None`）。

    原因优先级：只要有非 `__segment` 的 token 对 ⇒ `ALT_REASON_TOKEN`；
    否则（只有 `__segment` 门槛）⇒ `ALT_REASON_SEGMENT`；一个 token 都没有
    ⇒ `ALT_REASON_TOKEN`（游戏 `_has_tokens` 对空 `tokens` 恒假）。
    """
    pairs = _alt_token_pairs(alt)
    held = set()
    for t in (player_tokens or ()):
        try:
            src, tok = t
        except (TypeError, ValueError):
            continue
        held.add((str(src), str(tok)))
    if any(p in held for p in pairs):
        return None

    segs = [tok for src, tok in pairs if src == "__segment"]
    if segs:
        gate = set(str(s) for s in (segment_gate or ()))
        if any(s in gate for s in segs):
            return None

    if theoretical:
        done = set(str(s) for s in (passed or ()))
        cur = str(current_scenario) if current_scenario else None
        for src, _tok in pairs:
            if src == "__segment":
                continue          # ⚠️ 见 `alt_available` docstring
            if cur is not None and src == cur:
                return None
            if src not in done:
                return None

    if any(src != "__segment" for src, _tok in pairs) or not segs:
        return ALT_REASON_TOKEN
    return ALT_REASON_SEGMENT


def reachable_segments(tracks: Mapping[str, Mapping[str, Any]],
                       start_segment: str | None = None,
                       *,
                       available: Callable[[Mapping[str, Any]], bool] | None
                       = None,
                       ) -> tuple[list[str], list[dict[str, Any]]]:
    """沿**分支也算**的口径走出来的段序列（口径⑤⑥）。

    `tracks` = 「会议 → {轨道键: {default_segment, alternatives}}」
    （与 `segment_chain` 同结构；轨道键 = 前一段）。

    推进规则（游戏 `_Conference.get_out_segments` + `Campaign.get_front_plans`）：
      * 从「轨道键含 `start_segment`」的**第一场会议**开始（游戏
        `get_front_future_segments` 的口径），`start_segment=None` ⇒ 从第一场开始；
      * 每个 `prev` 段在该会议里的出边 =
        `default_segment`（主线）∪ `alternatives[].segment`（分支）；
      * **免费（`cost == 0`）且可选的分支会顶替 `default_segment`**
        （`campaign.py:497-499 / 508-511`）⇒ 主线那段**被跳过**，
        记进 `skipped`（口径⑦ 要标记）；同轨多个免费分支都可选时
        **只有最后一个**被提供（游戏的循环不 break，且只返回**一个**
        默认计划）；
      * **付费分支是额外选项**（不顶替主线）；
      * 某个 `prev` 在该会议里没有轨道 ⇒ **那条路终止**（游戏
        `get_plan_segment` 返回 None ⇒ `return`）；所有路都断 ⇒ 整体终止。

    `available(alt) -> bool` 判定一个分支能不能选；`None` = 全都可选（上界）。

    返回 `(段序列, 被跳过的主线段)`；`skipped` 的每一项是
    `{"conference", "segment", "replaced_by", "tokens", "cost"}`。
    """
    ordered: list[tuple[str, Mapping[str, Any]]] = [
        (str(name), tm) for name, tm in (tracks or {}).items() if tm]

    if start_segment is None:
        start_idx = 0
    else:
        start_idx = -1
        for i, (_name, tm) in enumerate(ordered):
            if str(start_segment) in tm:
                start_idx = i
                break
        if start_idx < 0:
            return [], []

    prevs: list[str | None] = [start_segment]
    out: list[str] = []
    skipped: list[dict[str, Any]] = []

    for name, tm in ordered[start_idx:]:
        nxt: list[str] = []
        for prev in prevs:
            if prev is None:
                data = next(iter(tm.values()), None)
            else:
                data = tm.get(prev)
            if not isinstance(data, Mapping):
                continue
            default = data.get("default_segment")
            alts = [a for a in (data.get("alternatives") or [])
                    if isinstance(a, Mapping)]
            free_ok = [a for a in alts
                       if _alt_cost(a) == 0
                       and (available is None or available(a))]
            paid_ok = [a for a in alts
                       if _alt_cost(a) != 0
                       and (available is None or available(a))]

            # ⚠️ 同轨有多个可选的免费分支时，游戏只提供**最后一个**：
            #    `get_front_plans` 的循环**不 break**（`campaign.py:497-499`
            #    / `508-511`）⇒ `default_segment` 被最后一个顶替，而返回值里
            #    **只有一个**默认计划 ⇒ 其余免费分支 UI 根本拿不到。
            offered_free = free_ok[-1] if free_ok else None

            if offered_free is not None:
                # 免费分支**顶替**主线 ⇒ 主线这段被跳过
                if default:
                    skipped.append({
                        "conference": name,
                        "segment": str(default),
                        "replaced_by": str(offered_free.get("segment") or ""),
                        "tokens": tuple(_alt_token_pairs(offered_free)),
                        "cost": _alt_cost(offered_free),
                    })
            elif default:
                nxt.append(str(default))

            for a in ([offered_free] if offered_free is not None else []) \
                    + paid_ok:
                seg = a.get("segment")
                if seg:
                    nxt.append(str(seg))

        if not nxt:
            break
        for s in nxt:
            if s not in out:
                out.append(s)
        prevs = list(dict.fromkeys(nxt))

    return out, skipped


def tokens_list_2_dict(tokens: Iterable[Any] | None) -> dict[str, list[str]]:
    """「(来源场景, token) 列表」→「来源场景 → 排序后的 token 列表」。

    游戏 `_tokens_list_2_dict`（`segments.pyc:15`）的等价实现。
    """
    nt: dict[str, list[str]] = defaultdict(list)
    for pair in (tokens or ()):
        try:
            s, t = pair
        except (TypeError, ValueError):
            continue
        nt[str(s)].append(str(t))
    return {k: sorted(v) for k, v in nt.items()}


def select_variant(needed_tokens: Mapping[Any, Mapping[str, Any]],
                   used_scenario_tokens: Mapping[Any, Any],
                   scenario: str,
                   campaign_tokens: Iterable[Any] | None) -> Any:
    """选一个场景该用的**变体**（游戏 `_Segment.variant_to_play` 的口径）。

    ⚠️ 规则是**反汇编 + settrace 实测**定出来的（不是猜的）：

    ```
    c_tokens = tokens_list_2_dict(campaign_tokens)   # 玩家 token 按来源分组
    for (s, v), tokens in needed_tokens.items():     # tokens = 候选规则
        if s != scenario: continue
        fetched = {k: sorted(t for t in vs if t in used[(scenario, k)])
                   for k, vs in c_tokens.items() if k in tokens}
        if tokens == fetched:
            return v                                # 首个命中即返回
    return None                                     # 全不命中
    ```

    * `needed_tokens` = 「(场景, 变体) → 候选规则（来源场景 → token 列表）」；
    * `used_scenario_tokens` = 「(场景, 来源场景) → 该场景可用的 token 集」；
    * ⚠️ **`fetched` 不按候选规则过滤 token** —— 只按「玩家持有 ∩ 场景可用」；
    * ⚠️ 命中条件是**整个分组结构相等**，不是集合包含；
    * 全不命中 ⇒ `None`（游戏退回该场景的默认变体）。

    实测：5 个战役 / 32 个存档 × 2 套输入 ⇒ **468/468 与游戏一致**。
    """
    c_tokens = tokens_list_2_dict(campaign_tokens)
    for (s, v), tokens in (needed_tokens or {}).items():
        if s != scenario:
            continue
        fetched: dict[str, list[str]] = {}
        for k, vs in c_tokens.items():
            if k not in tokens:
                continue
            allowed = used_scenario_tokens.get((scenario, k), ())
            sel = sorted(t for t in vs if t in allowed)
            if sel:
                fetched[k] = sel
        if dict(tokens) == fetched:
            return v
    return None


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
    #: 被**免费分支顶替**而跳过的主线段（含原因）—— 口径⑦ 要标记
    skipped_segments: Sequence[Mapping[str, Any]] = ()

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
        with io.open(path, "rb") as fh:
            raw = fh.read()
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


def _save_front_tracks(save, front: str) -> dict:
    """存档里某条战线的会议 → 轨道图（`document/fronts/<战线>/conferences/`）。

    ⚠️ **存档优先**：游戏自己的 `campaign_doc` 就是从存档的 `document/` 读的
    （`CampaignDoc._get_read_serialization` ⇒ `read_serialization(filename,
    'document')`）⇒ **存档那份才是玩家实际在用的战役文档**。
    """
    getter = getattr(save, "read_yaml", None)
    out: dict[str, Any] = {}
    if not callable(getter):
        return out
    base = "document/fronts/%s/conferences/" % front
    for n in _save_entry_names(save):
        if not n.startswith(base) or not n.endswith(".yml"):
            continue
        key = n[len(base):-4]
        if "/" in key:
            continue
        try:
            d = getter(n)
        except Exception:
            continue
        if isinstance(d, Mapping) and d.get("tracks"):
            out[key] = d["tracks"]
    return out


def _save_front_segments(save, front: str) -> dict[str, list]:
    """存档里某条战线的段 → situations（`document/fronts/<战线>/segments/`）。"""
    getter = getattr(save, "read_yaml", None)
    out: dict[str, list] = {}
    if not callable(getter):
        return out
    base = "document/fronts/%s/segments/" % front
    for n in _save_entry_names(save):
        if not n.startswith(base) or not n.endswith("/data.yml"):
            continue
        rest = n[len(base):-len("/data.yml")]
        if "/" in rest:
            continue
        try:
            d = getter(n)
        except Exception:
            continue
        if isinstance(d, Mapping):
            out[rest] = list(d.get("situations") or [])
    return out


def _save_front_required_tokens(save, front: str) -> dict[str, list]:
    """存档里某条战线的段 → `required_tokens`（变体候选表）。"""
    getter = getattr(save, "read_yaml", None)
    out: dict[str, list] = {}
    if not callable(getter):
        return out
    base = "document/fronts/%s/segments/" % front
    for n in _save_entry_names(save):
        if not n.startswith(base) or not n.endswith("/data.yml"):
            continue
        rest = n[len(base):-len("/data.yml")]
        if "/" in rest:
            continue
        try:
            d = getter(n)
        except Exception:
            continue
        if isinstance(d, Mapping) and d.get("required_tokens"):
            out[rest] = list(d["required_tokens"])
    return out


def _save_entry_names(save) -> list[str]:
    """存档内全部条目名（ZIP 顺序）。"""
    names = getattr(save, "list_names", None)
    if callable(names):
        try:
            return list(names())
        except Exception:
            return []
    return []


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


def _segment_unit_types(save, campaign_dir: Path, front: str) -> dict[str, Any]:
    """某条战线**各段**的 `unit_types.yml`（**存档优先**、游戏包回落）。

    ⚠️ 存档的 `document/` 才是玩家实际在用的战役文档（与 `_save_front_tracks`
    同理）；游戏包只作回落。返回「段名 → 原始映射」，**不做** int→int 过滤
    —— 过滤由 `chain_upgrade_pairs` 按路线做。
    """
    out: dict[str, Any] = {}
    sdir = campaign_dir / "fronts" / front / "segments"
    if sdir.is_dir():
        try:
            segs = sorted(p for p in sdir.iterdir() if p.is_dir())
        except OSError:
            segs = []
        for s in segs:
            m = _load_yaml(s / "unit_types.yml")
            if isinstance(m, Mapping):
                out[s.name] = m

    getter = getattr(save, "read_yaml", None)
    if callable(getter):
        base = "document/fronts/%s/segments/" % front
        suffix = "/unit_types.yml"
        for n in _save_entry_names(save):
            if not n.startswith(base) or not n.endswith(suffix):
                continue
            rest = n[len(base):-len(suffix)]
            if "/" in rest:
                continue
            try:
                d = getter(n)
            except Exception:
                continue
            if isinstance(d, Mapping):
                out[rest] = d          # 存档那份覆盖游戏包
    return out


def _front_required_tokens(campaign_dir: Path, front: str) -> dict:
    """某条战线的段 → `required_tokens` 原始列表（变体候选表）。

    ⚠️ 游戏包里是 **dict**（`{scenario, tokens, variant}`）；
    游戏的运行时形态是 SimpleNamespace ⇒ 读取时两种都支持。
    """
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
        if isinstance(d, Mapping) and d.get("required_tokens"):
            out[s] = list(d["required_tokens"])
    return out


def _rule_tokens(rt: Any) -> list[tuple[str, str]]:
    """一条 `required_tokens` 规则的 token 对列表。"""
    if isinstance(rt, Mapping):
        toks = rt.get("tokens")
    else:
        toks = getattr(rt, "tokens", None)
    out = []
    for pair in (toks or ()):
        try:
            s, t = pair
        except (TypeError, ValueError):
            continue
        out.append((str(s), str(t)))
    return out


def _rule_scenario(rt: Any) -> str | None:
    if isinstance(rt, Mapping):
        v = rt.get("scenario")
    else:
        v = getattr(rt, "scenario", None)
    return str(v) if v else None


def _rule_variant(rt: Any) -> str | None:
    if isinstance(rt, Mapping):
        v = rt.get("variant")
    else:
        v = getattr(rt, "variant", None)
    return str(v) if v else None


def _build_variant_tables(rules: Iterable[Any]) -> tuple[dict, dict]:
    """由 `required_tokens` 原始列表构造游戏口径的两张表。

    * `needed[(场景, 变体)]` = 候选规则（来源场景 → 排序后的 token 列表）；
    * `used[(场景, 来源场景)]` = 该场景**所有候选变体用到的 token 并集**
      （游戏 `_Segment.__init__:217-220` 的构造方式）。

    ⇒ `used` 的语义就是「这个场景**可能**用到哪些 token」。
    """
    needed: dict[tuple[str, str], dict[str, list[str]]] = {}
    used: dict[tuple[str, str], set[str]] = defaultdict(set)
    for rt in rules or ():
        scen = _rule_scenario(rt)
        variant = _rule_variant(rt)
        if not scen or not variant:
            continue
        pairs = _rule_tokens(rt)
        grouped = tokens_list_2_dict(pairs)
        needed[(scen, variant)] = grouped
        for src, toks in grouped.items():
            used[(scen, src)].update(toks)
    return needed, dict(used)


def variant_roster_ids(base_dir: Path, variant_dir: Path,
                        deleted_entities: Mapping[str, Any] | None,
                        kind: str = "units") -> set[int]:
    """**变体场景**的单位 id 集合（游戏的补计机制）。

    ⚠️ **变体不是独立名单** —— 游戏的 `VariantSerialization.load_yaml`
    （`variant_serialization.pyc:44-56`）是这么算的：

    ```
    var_entities = 变体目录里的实体（该文件不存在 ⇒ 空列表）
    if for_game and 基础有该文件:
        deleted = deleted_entities.get(kind)      # 要删掉的 id 集合
        var_entities = [e for e in var_entities if e['id'] not in deleted]
        var_entities += 基础里 id 不在 var_entities 的
    ```

    ⇒ **变体名册 = 基础 − 被删 + 变体新增**。

    ⚠️ **用户提醒过**：「变体名册单位不应该下降很多…… 不能只看变体的
       文件夹里有的文件」—— 变体目录里**只有该变体特有的单位**
       （实测 west 的 `bocage`：基础 63 条 ⇒ 变体 10~25 条），
       其余单位**必须从基础配置补进来**。
       ⚠️ 只看变体文件夹 ⇒ 我方单位数会从 32 掉到 9~15（**错的**）。

    `deleted_entities.yml` 的键：`units` / `hqs` / `stragglers` /
    `supply_sources` / `supply_hubs`；值 = 要删掉的 id 列表。
    """
    deleted = set()
    if deleted_entities:
        raw = deleted_entities.get(kind) or []
        for x in raw:
            try:
                deleted.add(int(x))
            except (TypeError, ValueError):
                continue

    def _ids(d: Path) -> list[dict]:
        p = d / ("units.yml" if kind == "units" else kind)
        if not p.is_file():
            return []
        raw = load_yaml_safe(p)
        return [x for x in (raw or []) if isinstance(x, dict)]

    var = _ids(variant_dir)
    # ⚠️ 变体自己的条目**原样保留**（游戏 `variant_serialization.py:52-55`
    #    只用 deleted 去挡**基础**条目）⇒ deleted 里出现变体自己的 id 时，
    #    变体那份仍然算数。实测 108 个变体里这种交集为 0，但口径按字节码写。
    var_ids = {int(e["id"]) for e in var if e.get("id") is not None}

    out = set(var_ids)
    # 基础里 id 不在（deleted ∪ 变体 id）的 ⇒ 补进来（游戏的合并语义）
    blocked = set(deleted) | var_ids
    base = _ids(base_dir)
    for e in base:
        if e.get("id") is None:
            continue
        uid = int(e["id"])
        if uid not in blocked:
            out.add(uid)
    return out


def _entity_entries(raw: Any) -> list[Mapping[str, Any]]:
    """YAML 列表 → 只留字典条目（坏条目跳过，不让整个名册崩掉）。"""
    if not isinstance(raw, (list, tuple)):
        return []
    return [x for x in raw if isinstance(x, Mapping)]


def _merged_entity_entries(var_entries: Sequence[Mapping[str, Any]],
                           base_entries: Sequence[Mapping[str, Any]],
                           deleted_ids: Iterable[int],
                           ) -> list[Mapping[str, Any]]:
    """游戏的合并语义（`variant_serialization.py:50-55`）。

    ```
    deleted = set(deleted_entities.get(ent_attr, []))
    deleted.update(e['id'] for e in var_entities)     # 变体自己的 id 也进 deleted
    var_entities.extend(e for e in base if e['id'] not in deleted)
    ```

    ⇒ **变体条目原样保留**；基础里 id 不在（`deleted_entities` ∪ 变体 id）
    的补进来。
    """
    var_ids: set[int] = set()
    for e in var_entries:
        v = e.get("id")
        if v is None:
            continue
        try:
            var_ids.add(int(v))
        except (TypeError, ValueError):
            continue
    blocked = set(deleted_ids) | var_ids
    out: list[Mapping[str, Any]] = list(var_entries)
    for e in base_entries:
        v = e.get("id")
        if v is None:
            continue
        try:
            uid = int(v)
        except (TypeError, ValueError):
            continue
        if uid not in blocked:
            out.append(e)
    return out


def _ids_from_entries(units: Iterable[Mapping[str, Any]],
                      enroute: Iterable[Mapping[str, Any]],
                      assets: Iterable[Mapping[str, Any]]) -> set[int]:
    """条目 → 单位 id（游戏 `_load_scenario_unit_ids` 的取法）。"""
    out: set[int] = set()
    for u in units:
        v = u.get("id")
        if v is not None:
            try:
                out.add(int(v))
            except (TypeError, ValueError):
                continue
    for src in (enroute, assets):
        for e in src:
            uu = e.get("unit")
            if not isinstance(uu, Mapping):
                continue
            v = uu.get("id")
            if v is not None:
                try:
                    out.add(int(v))
                except (TypeError, ValueError):
                    continue
    return out


def _deleted_ids(deleted_entities: Mapping[str, Any] | None,
                 key: str) -> set[int]:
    out: set[int] = set()
    if not deleted_entities:
        return out
    for x in (deleted_entities.get(key) or []):
        try:
            out.add(int(x))
        except (TypeError, ValueError):
            continue
    return out


def variant_roster_unit_ids(base_dir: Path, variant_dir: Path,
                            deleted_entities: Mapping[str, Any] | None = None
                            ) -> set[int]:
    """**变体场景**的单位 id 集合 —— 三文件（游戏包目录版）。

    ⚠️ 三个文件的合并规则**不一样**（`variant_serialization.pyc` 字节码 +
    `scenario_data_validation.variant_deleted_attrs`）：

    | 文件 | 在 `_entity_filenames` 里？ | 规则 |
    |---|---|---|
    | `units.yml` | 是（键 `units`） | 变体条目 + 基础里 id 不在（deleted ∪ 变体 id）的 |
    | `prepositioned_assets.yml` | 是（键 **`pp_assets`**） | 同上，身份是**条目自己的 `id`** |
    | `enroute_units.yml` | **否** | **只看变体目录**；变体没这文件 ⇒ 基础的在途单位**不继承** |

    与游戏真值对拍（`docs/证据脚本/e176_variant_three_files.py`）：
    本口径 **108/108** 一致；只看 `units.yml` 的旧口径 **90/108** 不一致。

    `deleted_entities` 不给 ⇒ 读 `<variant_dir>/deleted_entities.yml`。
    """
    if deleted_entities is None:
        deleted_entities = _load_yaml(variant_dir / "deleted_entities.yml")

    def _e(d: Path, fn: str) -> list[Mapping[str, Any]]:
        return _entity_entries(_load_yaml(d / fn))

    units = _merged_entity_entries(
        _e(variant_dir, "units.yml"), _e(base_dir, "units.yml"),
        _deleted_ids(deleted_entities, "units"))
    # ⚠️ enroute_units.yml 不在 _entity_filenames ⇒ 只看变体目录
    enroute = _e(variant_dir, "enroute_units.yml")
    assets = _merged_entity_entries(
        _e(variant_dir, "prepositioned_assets.yml"),
        _e(base_dir, "prepositioned_assets.yml"),
        _deleted_ids(deleted_entities, "pp_assets"))
    return _ids_from_entries(units, enroute, assets)


def variant_roster_ids_from_save(save, scenario_id: str, variant: str
                                 ) -> set[int]:
    """变体名册 —— **优先从存档**读（与 `scenario_roster_ids` 同口径）。

    存档的 `document/scenarios/<场景>/variants/<变体>/` 与游戏包**逐字节相同**
    ⇒ 存档优先，且不受游戏目录改动影响。

    合并规则与 `variant_roster_unit_ids` 完全一致（三文件，见那里的表）。
    """
    getter = getattr(save, "read_yaml", None)
    if not callable(getter):
        return set()
    base = "document/scenarios/%s/" % scenario_id
    vpre = base + "variants/%s/" % variant

    def _g(rel):
        try:
            return getter(rel)
        except Exception:
            return None

    names = ("units.yml", "enroute_units.yml", "prepositioned_assets.yml")
    var_raw = {n: _g(vpre + n) for n in names}
    base_raw = {n: _g(base + n) for n in names}
    if all(v is None for v in var_raw.values()) and \
            all(v is None for v in base_raw.values()):
        # 存档里既没有基础也没有变体 ⇒ 交给调用方回落游戏包
        return set()

    deleted = _g(vpre + "deleted_entities.yml")
    if not isinstance(deleted, Mapping):
        deleted = {}

    units = _merged_entity_entries(
        _entity_entries(var_raw["units.yml"]),
        _entity_entries(base_raw["units.yml"]),
        _deleted_ids(deleted, "units"))
    enroute = _entity_entries(var_raw["enroute_units.yml"])
    assets = _merged_entity_entries(
        _entity_entries(var_raw["prepositioned_assets.yml"]),
        _entity_entries(base_raw["prepositioned_assets.yml"]),
        _deleted_ids(deleted, "pp_assets"))
    return _ids_from_entries(units, enroute, assets)


def load_yaml_safe(path: Path) -> Any:
    """读一个 YAML（读不到 / 解析失败 ⇒ None）。"""
    return _load_yaml(path)


def scenario_roster_ids(save, campaign_dir: Path, scenario_id: str) -> set[int]:
    """场景名册的单位 id（三个文件）。

    ⚠️ **数据源优先级：存档 → 游戏包**。

    存档的 `document/scenarios/<场景>/` 里就是**玩家存档实际用的那份配置**
    （实测与游戏包**逐字节相同**）⇒ 优先读它有两个好处：
    * **不受游戏目录改动影响**（实测 2026-12-06 12:55：本机
      `_packages/base/data/campaigns/west.usc` 被兄弟项目清空重建，
      只读游戏包会算出 **0** 个单位）；
    * 它就是**玩家实际打过的那份**，语义上更贴。

    存档里没有 ⇒ 回落游戏包（<战役>.usc/scenarios/<场景>/）。

    三个文件（游戏 `_load_scenario_unit_ids` 的口径）：
    `units.yml` + `enroute_units.yml` + `prepositioned_assets.yml`。
    """
    from_save = None
    getter = getattr(save, "read_yaml", None)
    if callable(getter):
        try:
            from_save = {
                "units": getter("document/scenarios/%s/units.yml" % scenario_id),
                "enroute": getter("document/scenarios/%s/enroute_units.yml"
                                 % scenario_id),
                "assets": getter("document/scenarios/%s/prepositioned_assets.yml"
                                 % scenario_id),
            }
        except Exception:
            from_save = None

    def _pkg(kind: str, fn: str) -> Any:
        p = campaign_dir / "scenarios" / scenario_id / fn
        return _load_yaml(p)

    if from_save is not None:
        units = from_save.get("units")
        enroute = from_save.get("enroute")
        assets = from_save.get("assets")
        if units is not None or enroute is not None or assets is not None:
            return roster_unit_ids(units or [], enroute or [], assets or [])

    return roster_unit_ids(
        _pkg("units", "units.yml"),
        _pkg("enroute", "enroute_units.yml"),
        _pkg("assets", "prepositioned_assets.yml"),
    )


def _scenario_roster_ids(campaign_dir: Path, scenario_id: str) -> set[int]:
    """场景名册的单位 id（三个文件）—— **只从游戏包**（旧的内部用法）。"""
    sd = campaign_dir / "scenarios" / scenario_id
    if not sd.is_dir():
        return set()
    return roster_unit_ids(
        _load_yaml(sd / "units.yml") or [],
        _load_yaml(sd / "enroute_units.yml") or [],
        _load_yaml(sd / "prepositioned_assets.yml") or [],
    )


# ---------------------------------------------------------------- 显示名
#
# 路线路图上要显示**游戏内显示名**（段名 / 单位名），不是底层键名。
# 名字**绝不自己翻译**（规范 §5.7）⇒ 这里只产出**本地化键**，由显示层查 locale。

def segment_name_keys(save, campaign_dir, front: str) -> dict[str, str]:
    """某条战线各段的 `name_brief` 本地化键（**存档优先**、游戏包回落）。

    ⚠️ 存档的 `document/` 才是玩家实际在用的战役文档（与 `_save_front_segments`
    同理）⇒ 存档那份**覆盖**游戏包。返回「段 id → 本地化键」；
    没有 `name_brief` 的段**不出现**（显示层回落显示段 id）。
    """
    out: dict[str, str] = {}
    if campaign_dir is not None:
        sdir = Path(campaign_dir) / "fronts" / front / "segments"
        if sdir.is_dir():
            try:
                segs = sorted(p for p in sdir.iterdir() if p.is_dir())
            except OSError:
                segs = []
            for s in segs:
                d = _load_yaml(s / "data.yml")
                if isinstance(d, Mapping) and d.get("name_brief"):
                    out[s.name] = str(d["name_brief"])
    getter = getattr(save, "read_yaml", None)
    if not callable(getter):
        return out
    base = "document/fronts/%s/segments/" % front
    for n in _save_entry_names(save):
        if not n.startswith(base) or not n.endswith("/data.yml"):
            continue
        rest = n[len(base):-len("/data.yml")]
        if "/" in rest:
            continue
        try:
            d = getter(n)
        except Exception:
            continue
        if isinstance(d, Mapping) and d.get("name_brief"):
            out[rest] = str(d["name_brief"])
    return out


def _unit_name_key(entry) -> tuple[int, str] | None:
    """一个名册条目 → (单位 id, `name_brief`)；没有就 None。

    `units.yml` 的条目自己带 id/name_brief；`enroute_units.yml` 与
    `prepositioned_assets.yml` 的名字在 `unit` 子对象里（且**常常没有**名字键）。
    """
    if not isinstance(entry, Mapping):
        return None
    for cand in (entry, entry.get("unit")):
        if not isinstance(cand, Mapping):
            continue
        if cand.get("id") is None or not cand.get("name_brief"):
            continue
        try:
            uid = int(cand["id"])
        except (TypeError, ValueError):
            continue
        return uid, str(cand["name_brief"])
    return None


def _collect_unit_name_keys(entries, out: dict[int, str]) -> None:
    """把一批名册条目的名字键收进 `out`（**先到先得**，不覆盖已有的）。"""
    for e in (entries or ()):
        kv = _unit_name_key(e)
        if kv is not None:
            out.setdefault(*kv)


def save_unit_name_keys(save) -> dict[int, str]:
    """存档里的「单位 id → `name_brief`」，按优先级三层（先到先得）：

    1. 根 `units.yml` —— 玩家**当前**单位（玩家改过的名字写在这里）；
    2. `document/units.yml` —— 战役文档里的**全部**单位（后续登场的单位
       此刻不在根 `units.yml` 里 ⇒ 靠这一层）；
    3. `document/scenarios/*` 的三个名册文件 —— 兜底。

    ⚠️ 实测（west 战役）：`document/units.yml` 覆盖后续登场单位 **100%**，
    且它的键比游戏包场景名册的更准（id=663 只有它那份键在中英都能取到）。
    """
    out: dict[int, str] = {}
    ru = getattr(save, "root_units", None)
    if callable(ru):
        try:
            _collect_unit_name_keys(ru(), out)
        except Exception:
            pass
    getter = getattr(save, "read_yaml", None)
    if not callable(getter):
        return out
    try:
        _collect_unit_name_keys(getter("document/units.yml"), out)
    except Exception:
        pass
    for n in _save_entry_names(save):
        if not n.startswith("document/scenarios/"):
            continue
        if not (n.endswith("/units.yml") or n.endswith("/enroute_units.yml")
                or n.endswith("/prepositioned_assets.yml")):
            continue
        try:
            _collect_unit_name_keys(getter(n), out)
        except Exception:
            continue
    return out


def campaign_unit_name_keys(campaign_dir) -> dict[int, str]:
    """游戏包里的「单位 id → `name_brief`」（场景名册，先到先得）。"""
    out: dict[int, str] = {}
    if campaign_dir is None:
        return out
    sd = Path(campaign_dir) / "scenarios"
    if not sd.is_dir():
        return out
    try:
        scs = sorted(p for p in sd.iterdir() if p.is_dir())
    except OSError:
        return out
    for sc in scs:
        for fn in ("units.yml", "enroute_units.yml", "prepositioned_assets.yml"):
            p = sc / fn
            if p.exists():
                _collect_unit_name_keys(_load_yaml(p), out)
    return out


# ---------------------------------------------------------------- 进度 / 已登场
#
# ⚠️ 全部**只读**；一个现有签名都没改（`docs/核心库调用说明.md` 的签名被测试冻结）。
# ⚠️ `games/<场景>/` 是「**已开始**」而不是「已打完」—— 实测 4 个存档：
#    在战斗中的存档，`in_state.scenario` 一定也在 `games/` 里
#    ⇒ 判「已打完 / 进行中」必须再对上 `in_state.scenario`。


def started_scenarios(save) -> list[str]:
    """存档里**已开始**过的关卡 id（`games/<场景>/` 目录名，含当前战斗）。"""
    return list(_save_game_dirs(save))


def campaign_progress(save) -> dict[str, Any]:
    """当前进度（只读）。

    返回
    ----
    ``{"current_scenario", "segment_finished", "completed", "lost_scenario",
       "fronts": {战线: {"segment", "situation_idx", "played_segments"}}}``

    `situation_idx` = **段内第几关**（0 基，指向该段 `situations` 的第几项）。
    实测：法国线 ``[[], ["overlord"], ["bocage"], ["normandy_breakout"]]``
    + ``situation_idx=1`` ⇒ 当前关卡正是 `overlord`；这一节打完后
    ``situation_idx=3`` 且 ``segment_finished=True``。
    """
    try:
        main = save.root_main() or {}
    except Exception:
        main = {}
    in_state = main.get("in_state") or {}
    if not isinstance(in_state, Mapping):
        in_state = {}
    fronts: dict[str, dict[str, Any]] = {}
    for front, fd in (in_state.get("fronts") or {}).items():
        if not isinstance(fd, Mapping):
            continue
        _idx = fd.get("situation_idx")
        fronts[str(front)] = {
            "segment": (str(fd["segment"]) if fd.get("segment") else None),
            "situation_idx": (_idx if isinstance(_idx, int)
                              and not isinstance(_idx, bool) else None),
            "played_segments": [str(x) for x in (fd.get("played_segments") or ())],
        }
    _cur = in_state.get("scenario")
    _lost = in_state.get("lost_scenario")
    return {
        "current_scenario": (str(_cur) if _cur else None),
        "segment_finished": bool(in_state.get("segment_finished")),
        "completed": bool(in_state.get("completed")),
        "lost_scenario": (str(_lost) if _lost else None),
        "fronts": fronts,
    }


def scenario_status(save) -> dict[str, str]:
    """**已开始**的关卡 id → 状态（``"current"`` / ``"started"``）。

    没出现在返回里的关卡 id = **未开始**（调用方自行当 ``future``）。
    """
    cur = campaign_progress(save)["current_scenario"]
    out: dict[str, str] = {}
    for sc in started_scenarios(save):
        out[sc] = "current" if (cur and sc == cur) else "started"
    return out


def _save_root_units(save) -> list:
    """存档根 `units.yml`（玩家当前部队）。取不到 ⇒ 空列表。"""
    ru = getattr(save, "root_units", None)
    if callable(ru):
        try:
            d = ru()
            if isinstance(d, list):
                return d
        except Exception:
            pass
    getter = getattr(save, "read_yaml", None)
    if callable(getter):
        try:
            d = getter("units.yml")
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _progress_context(save, paths=None, data=None):
    """(paths, 战役目录, 玩家单位 id 集合)；缺游戏包 / 缺字段 ⇒ 降级不抛。

    ⚠️ `data` 只是**签名对称**（与 `future_appearances` 一致），这里用不到
    `CampaignData` —— 不构造它，省掉一次游戏包扫描。
    """
    from .paths import CorePaths

    paths = paths or CorePaths.discover()
    try:
        main = save.root_main() or {}
    except Exception:
        main = {}
    campaign_id = str(main.get("campaign_id") or "") or None
    if not campaign_id:
        return paths, None, set()
    campaign_dir = _find_campaign_dir(paths, campaign_id)
    if campaign_dir is None:
        return paths, None, set()
    type_table = _unit_type_table(paths)
    player_ids = _player_unit_ids(save, type_table,
                                  player_faction_of(_save_document_main(save)))
    return paths, campaign_dir, player_ids


def past_appearances(save, paths=None, data=None) -> dict[int, int]:
    """每个玩家单位**已经登场过几次**（**含当前正在打的这一关**）。

    口径（用户 2026-12-07 拍板）
    --------------------------
    * 范围 = 存档 `games/<场景>/`（已开始的关卡，含当前战斗）；
    * 计数 = 按**关卡数**（与 `future_appearances` 同口径）；
    * 段级升级传播 = **现实已打段 + 当前段**的 `unit_types.yml`
      （同一个 `count_appearances`）—— 与剩余登场口径一致，两列才不打架。

    ⚠️ `reverted_games` / `lost_scenario` 在实测的 4 个存档里都是空
    ⇒ 「撤销 / 失败后 `games/` 目录还在不在」**未验证**；按「目录在 = 已开始」处理。
    """
    _paths, campaign_dir, player_ids = _progress_context(save, paths, data)
    if campaign_dir is None or not player_ids:
        return {}
    scenario_units: dict[str, set[int]] = {}
    for sc in started_scenarios(save):
        ids = scenario_roster_ids(save, campaign_dir, sc)
        if ids:
            scenario_units[sc] = ids

    upgrade_pairs: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    prog = campaign_progress(save)
    for front, fd in prog["fronts"].items():
        segs = list(fd.get("played_segments") or ())
        cur = fd.get("segment")
        if cur and cur not in segs:
            segs.append(cur)
        sut = _segment_unit_types(save, campaign_dir, front)
        for pair in chain_upgrade_pairs(sut, segs):
            if pair not in seen:
                seen.add(pair)
                upgrade_pairs.append(pair)
    return count_appearances(scenario_units, player_ids, upgrade_pairs)


def current_scenario_player_units(save, paths=None, data=None) -> set[int]:
    """当前关卡名册里、玩家**现存**的单位 id（标红候选的来源）。

    * 名册 = 当前场景的三文件名册（存档优先），只取玩家阵营；
    * 「现存」= 存档根 `units.yml` 里还在（根表只装**已登场过**的单位）。
      ⚠️ 阵亡单位是否由游戏从根表移除**未直接验证** —— 现存判据就是「在根表里」。

    ⚠️ **不能用** `games/<场景>/units.yml`：那是「**已激活**」名单 ——
      overlord 实测 30 个里 29 个是德军、盟军只落地 1 个。
    """
    _paths, campaign_dir, player_ids = _progress_context(save, paths, data)
    if campaign_dir is None or not player_ids:
        return set()
    cur = campaign_progress(save)["current_scenario"]
    if not cur:
        return set()
    roster = scenario_roster_ids(save, campaign_dir, cur)
    alive: set[int] = set()
    for u in _save_root_units(save):
        if isinstance(u, Mapping) and u.get("id") is not None:
            try:
                alive.add(int(u["id"]))
            except (TypeError, ValueError):
                continue
    return (roster & player_ids) & alive


def route_transfer_edges(save, paths=None, data=None, routes=None) -> list[dict]:
    """所选路线**未来段**上的跨 ID 转场边（与 `future_appearances` 同一组边）。

    游戏口径（`Campaign._find_unit_appearances`，`campaign.py:725-760`）：只取
    **未来段**（不含当前段）各自的 `unit_types.yml` 里的 int→int 条目，同一对
    跨段只算一次。显示层要合并行时必须用**这一组**边，否则会与数字对不上。

    返回 `[{"front", "segment", "from", "to"}]`（按路线顺序，同一对只留第一次
    出现的段）。缺游戏包 / 缺字段 ⇒ 空列表，不抛异常。
    """
    from .paths import CorePaths

    paths = paths or CorePaths.discover()
    try:
        main = save.root_main() or {}
    except Exception:
        return []
    in_state = main.get("in_state") or {}
    if not isinstance(in_state, Mapping):
        return []
    campaign_id = str(main.get("campaign_id") or "") or None
    if not campaign_id:
        return []
    campaign_dir = _find_campaign_dir(paths, campaign_id)
    if campaign_dir is None:
        return []

    out: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for front, fdata in (in_state.get("fronts") or {}).items():
        if not isinstance(fdata, Mapping):
            continue
        cur_segment = fdata.get("segment") or None
        tracks = (_save_front_tracks(save, str(front))
                  or _front_tracks(campaign_dir, str(front)))
        chain: list[str] = []
        if cur_segment:
            chain.append(str(cur_segment))
        _route = (routes or {}).get(str(front))
        if _route is not None:
            if isinstance(_route, Mapping):
                _segs = [str(x) for x in (_route.get("route") or ())]
                if _segs and cur_segment and _segs[0] == str(cur_segment):
                    _segs = _segs[1:]
            else:
                _segs = [str(x) for x in (_route or ())]
            for seg in _segs:
                if seg not in chain:
                    chain.append(seg)
        else:
            for seg in segment_chain(
                    tracks,
                    start_segment=(str(cur_segment) if cur_segment else None)):
                if seg not in chain:
                    chain.append(seg)
        future_only = [s for s in chain if s != cur_segment]
        table = _segment_unit_types(save, campaign_dir, str(front))
        for seg in future_only:
            for frm, to in unit_upgrade_pairs(table.get(seg)):
                pair = (int(frm), int(to))
                if pair in seen:
                    continue
                seen.add(pair)
                out.append({"front": str(front), "segment": str(seg),
                            "from": pair[0], "to": pair[1]})
    return out


def transfer_row_plan(rows, own_counts, edges, held=(), current_roster=()):
    """纯逻辑：按**存档事实**把「同一身份」的两行合并成一行（不改任何计数）。

    判定只用两样存档事实（`Campaign._upgrade_units_for_segment`，
    `campaign.py:1616`；2026-12-07 字节码 + 真实存档取证）：
      * `to` 已经在玩家部队里 ⇒ 转场**已经发生**，`from` 是游戏**不删除**的
        旧单位（实测此后永久冻结、不再出场）⇒ 隐藏 `from`；
      * `to` 还不在玩家部队里 ⇒ 转场**还没发生**，而 `from` 那一行的数字
        **已经含** `to` 的场次（游戏 `d[from] += copy_d[to]`）⇒ 隐藏 `to`。

    安全阀（宁可多显示一行，也不吞掉真实场次）：
      * `to` 自己没有未来场次 ⇒ 不动（没有可合并的东西）；
      * 要隐藏的单位正在当前这一关出场 ⇒ 不隐藏；
      * 继承链上游已被隐藏时，不再隐藏下游（否则下游的场次会从表里消失）。

    `own_counts` = **不带继承**的「自己未来登场几次」；`rows` = 表里现有的行。
    返回要隐藏的单位 id 集合。
    """
    row_ids = {int(r) for r in (rows or ())}
    own = {int(k): int(v) for k, v in (own_counts or {}).items()}
    held_ids = {int(x) for x in (held or ())}
    cur_ids = {int(x) for x in (current_roster or ())}
    hidden: set[int] = set()
    for e in (edges or ()):
        if isinstance(e, Mapping):
            frm, to = int(e["from"]), int(e["to"])
        else:
            frm, to = int(e[0]), int(e[1])
        if own.get(to, 0) <= 0:
            continue
        if to in held_ids:
            if (frm in row_ids and frm not in cur_ids
                    and own.get(frm, 0) <= 0):
                hidden.add(frm)
        elif (to in row_ids and to not in cur_ids
              and frm in row_ids and frm not in hidden):
            hidden.add(to)
    return hidden


# ---------------------------------------------------------------- 顶层 API

def future_appearances(save, paths=None, data=None, *,
                       include_branches: bool = False,
                       theoretical_tokens: bool = False,
                       routes: Mapping[str, Any] | None = None,
                       ) -> AppearanceReport:
    """算出「每个玩家单位后续还会登场几次」。

    参数
    ----
    save  : `save_modifier_core.Save`（或任何有 `root_main()` /
            `read_yaml()` 的对象）—— **只读**；
    paths : 路径集合；不给就自动探测；
    data  : 已有的 `CampaignData`（避免重复探测）；
    include_branches
        : **是否把分支（`alternatives`）也算进去**。
          `False`（默认）= **游戏自己的历史线口径**（只沿 `default_segment`），
          与游戏界面上的「剩余场景」**逐单位一致**；
          `True` = 扩展口径（§27 口径③⑨⑩）：分支场景也计入；
    theoretical_tokens
        : 变体判定用什么 token 集合。
          `False`（默认）= 玩家**实际**持有的 token（存档 `tokens`）；
          `True` = **理论最大** token 集（未来所有场景的 token 全收）——
          §27 口径③ 要的输入。
    routes
        : **玩家指定的路线**（路线路图功能）—— `{战线: 路线}`。
          值可以是段序列，也可以是 `routes.route_to()` 的返回值（带 `edges`）。
          给了就**用它当链**，不再自动推分支可达性；没给的战线按历史线。
          ⚠️ 变体判定仍由 `include_branches` 控制（`routes` 只换链）。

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

    # 玩家实际持有的 token（存档根 `main.yml` 的 `tokens`）
    player_tokens: list[tuple[str, str]] = []
    for pair in (main.get("tokens") or ()):
        try:
            s, t = pair
        except (TypeError, ValueError):
            continue
        player_tokens.append((str(s), str(t)))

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
    #: 段 → (needed, used) 两张变体表
    variant_tables: dict[str, tuple[dict, dict]] = {}
    #: 被免费分支顶替而跳过的主线段（口径⑦）
    skipped_segments: list[dict[str, Any]] = []

    # 分支可选性要用的三样东西（口径⑤⑥）
    held_tokens = set(player_tokens)
    # 现实里「已打过 / 正停在」的段（`__segment` 门槛用）
    reality_segments: set[str] = set()
    for _f, _fd in fronts_state.items():
        if not isinstance(_fd, Mapping):
            continue
        if _fd.get("segment"):
            reality_segments.add(str(_fd["segment"]))
        for _s in (_fd.get("played_segments") or ()):
            reality_segments.add(str(_s))

    # 每条战线的轨道图（**存档优先**）与「上一段」
    front_tracks: dict[str, dict] = {}
    front_prev: dict[str, str | None] = {}
    for front, fdata in fronts_state.items():
        if not isinstance(fdata, Mapping):
            continue
        front_tracks[str(front)] = (
            _save_front_tracks(save, str(front))
            or _front_tracks(campaign_dir, str(front)))
        _played = fdata.get("played_segments") or []
        _cur = fdata.get("segment") or None
        # ⚠️ 游戏的计划查询用 `played_segments[-1]`
        #    （`campaign.py:485` / `front.py:78`），不是 `segment`
        front_prev[str(front)] = (str(_played[-1]) if _played
                                  else (str(_cur) if _cur else None))

    # ---- 分支可达性（口径⑤⑥）----
    # `['__segment', 段名]` 门槛可能指向**别的战线**的段 ⇒ 用定点迭代：
    # 「现实已打/正停在的段 ∪ 各战线可达段」当门槛，直到不再增长。
    branch_reach: dict[str, list[str]] = {}
    branch_skipped: dict[str, list[dict[str, Any]]] = {}
    if include_branches and not routes:
        def _mk_available(gate):
            def _available(alt):
                return alt_available(
                    alt,
                    player_tokens=held_tokens,
                    current_scenario=current_scenario,
                    passed=passed,
                    segment_gate=gate,
                    theoretical=theoretical_tokens)
            return _available

        gate: set[str] = set(reality_segments)
        for _round in range(4):
            reach_all: dict[str, list[str]] = {}
            skip_all: dict[str, list[dict[str, Any]]] = {}
            for _fname, _tr in front_tracks.items():
                _r, _s = reachable_segments(_tr, front_prev[_fname],
                                            available=_mk_available(gate))
                reach_all[_fname] = _r
                skip_all[_fname] = _s
            new_gate = set(reality_segments)
            for _r in reach_all.values():
                new_gate.update(_r)
            branch_reach, branch_skipped = reach_all, skip_all
            if new_gate == gate:
                break
            gate = new_gate

    for front, fdata in fronts_state.items():
        if not isinstance(fdata, Mapping):
            continue
        cur_segment = fdata.get("segment") or None
        tracks = front_tracks.get(str(front)) or {}
        segments = _save_front_segments(save, str(front)) or \
            _front_segments(campaign_dir, str(front))

        # ⚠️ 游戏的未来场景 = **当前段的全部场景** + 未来段的场景
        #    （`front.get_front_current_and_future_scenarios`：当前段用
        #      `segment.get_all_scenarios()` 取**全部** situations，
        #      不只取当前位置之后的）⇒ 当前段**也要**进链。
        chain: list[str] = []
        if cur_segment:
            chain.append(str(cur_segment))
        _route = (routes or {}).get(str(front))
        if _route is not None:
            # 玩家指定的路线：段序列 or route_to() 的返回值
            if isinstance(_route, Mapping):
                _segs = [str(x) for x in (_route.get("route") or ())]
                # route_to 的 route 含起点 ⇒ 去掉与当前段重复的头
                if _segs and cur_segment and _segs[0] == str(cur_segment):
                    _segs = _segs[1:]
                _edges = list(_route.get("edges") or ())
            else:
                _segs = [str(x) for x in (_route or ())]
                _edges = []
            for seg in _segs:
                if seg not in chain:
                    chain.append(seg)
            # 口径⑦：选了分支 ⇒ 那场会议的主线段**没走**，记进 skipped_segments
            for _e in _edges:
                if not isinstance(_e, Mapping) or _e.get("kind") == "default":
                    continue
                _tm = (tracks or {}).get(str(_e.get("conference") or ""))
                _data = _tm.get(str(_e.get("from"))) if isinstance(_tm, Mapping) else None
                _default = (_data or {}).get("default_segment") \
                    if isinstance(_data, Mapping) else None
                if not _default:
                    continue
                skipped_segments.append({
                    "front": str(front),
                    "conference": str(_e.get("conference") or ""),
                    "segment": str(_default),
                    "replaced_by": str(_e.get("to") or ""),
                    "tokens": tuple(_e.get("tokens") or ()),
                    "cost": int(_e.get("cost") or 0),
                })
        elif include_branches:
            # ⚠️ 扩展口径**不能**再并入历史主线：免费分支有 token 时会**顶替**
            #    主线（`campaign.py:497-499`）⇒ 被顶替的那段**不经历**
            #    （§27 口径③ 的推论：拿齐 token ⇒ 跳关场次不计入统计）。
            #    主线段在「没被顶替」时本来就在 `branch_reach` 里。
            for seg in branch_reach.get(str(front), ()):
                if seg not in chain:
                    chain.append(seg)
            for sk in branch_skipped.get(str(front), ()):
                entry = dict(sk)
                entry["front"] = str(front)
                skipped_segments.append(entry)
        else:
            for seg in segment_chain(tracks, start_segment=str(cur_segment)
                                     if cur_segment else None):
                if seg not in chain:
                    chain.append(seg)

        # 段级升级（**只取路线上的未来段** —— 游戏 `get_front_future_segments`
        # 不含当前段，也不含路线外的段）
        future_only = [s for s in chain if s != cur_segment]
        for pair in chain_upgrade_pairs(
                _segment_unit_types(save, campaign_dir, str(front)),
                future_only):
            if pair not in seen_upgrade:
                seen_upgrade.add(pair)
                upgrade_pairs.append(pair)

        # 变体表（该战线**所有**段，不只链上的）——
        # 变体判定要按场景找规则，规则分布在各段的 `required_tokens` 里
        rules = []
        for seg, rt in _save_front_required_tokens(save, str(front)).items():
            rules.extend(rt)
        if not rules:
            for seg, rt in _front_required_tokens(campaign_dir,
                                                   str(front)).items():
                rules.extend(rt)
        needed, used = _build_variant_tables(rules)
        variant_tables[str(front)] = (needed, used)

        for sc in scenarios_from_segments(segments, chain):
            if sc in passed or sc == current_scenario:
                continue
            if sc not in scenario_units:
                scenario_units[sc] = scenario_roster_ids(save, campaign_dir, sc)
                scenario_order.append(sc)

    # ---- 变体判定（扩展口径）----
    # ⚠️ 历史线口径（默认）**不**做变体判定 —— 游戏算历史线时读的是
    #    **基础配置**的名册（`scenarios/<id>/units.yml`），不算变体名册。
    if include_branches:
        # 理论最大 token 集：这个战役所有段的 required_tokens 全收
        if theoretical_tokens:
            max_pairs: set[tuple[str, str]] = set(player_tokens)
            for needed, _used in variant_tables.values():
                for toks in needed.values():
                    for src, lst in toks.items():
                        for t in lst:
                            max_pairs.add((src, t))
            eff_tokens = sorted(max_pairs)
        else:
            eff_tokens = player_tokens

        for front, (needed, used) in variant_tables.items():
            for (scen, _variant), _toks in needed.items():
                if scen not in scenario_units:
                    continue
                sel = select_variant(needed, used, scen, eff_tokens)
                if not sel:
                    continue
                # ⚠️ 变体名册 = **基础 − 删除 + 变体新增**（游戏的补计机制）
                scen_dir = campaign_dir / "scenarios" / scen
                var_dir = scen_dir / "variants" / sel
                ids = variant_roster_ids_from_save(save, scen, sel)
                if not ids and var_dir.is_dir():
                    # 存档里没有 ⇒ 回落游戏包（三文件口径）
                    ids = variant_roster_unit_ids(scen_dir, var_dir)
                if ids:
                    scenario_units[scen] = ids & player_ids or scenario_units[scen]

    counts = count_appearances(scenario_units, player_ids, upgrade_pairs)
    return AppearanceReport(campaign_id=campaign_id,
                            player_faction=player_faction,
                            current_scenario=current_scenario,
                            counts=counts,
                            scenarios=scenario_order,
                            skipped_segments=tuple(skipped_segments))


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
