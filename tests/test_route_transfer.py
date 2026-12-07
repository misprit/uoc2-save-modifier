"""跨 ID 转场（段级 `unit_types.yml` 的 int→int）：按**存档事实**合并成一行。

原版游戏（2026-12-07 字节码 + 真实存档取证，见 `docs/开发上下文.md` §5.1dn）：
  * 统计：`Campaign._find_unit_appearances`（`campaign.py:725`）对**未来段**的
    每条边做 `d[from] += copy_d[to]`（一次性、用传播前副本）⇒ **继承之前**
    from 那一行就已经含 to 的场次；
  * 运行时：`end_conference` 进入新段时 `_upgrade_units_for_segment`
    （`campaign.py:1616`）把 from 复制成 to（xp / 兵力 / 特种兵 / 补给 / HQ
    继承，type 与名字换成 to 的），**旧单位不删除**、此后永久冻结。

用户口径（2026-12-07 拍板）：只显示一行；计数完全沿用游戏算法；
**继承前就必须显示「自己 + 继承对象」的场次之和**。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from save_modifier_core import appearances as ap  # noqa: E402


class TestTransferRowPlan(unittest.TestCase):
    """纯逻辑：按存档事实决定隐藏哪一行。"""

    def test_pending_transfer_hides_the_successor(self):
        """to 还不在玩家部队里 ⇒ 转场未发生 ⇒ from 那行已含 to 的场次 ⇒ 隐藏 to。"""
        hidden = ap.transfer_row_plan(rows=[10, 20], own_counts={20: 3},
                                      edges=[(10, 20)], held=set())
        self.assertEqual(hidden, {20})

    def test_applied_transfer_hides_the_predecessor(self):
        """to 已在玩家部队里 ⇒ 转场已发生 ⇒ from 是游戏不删的旧单位 ⇒ 隐藏 from。"""
        hidden = ap.transfer_row_plan(rows=[10, 20], own_counts={20: 3},
                                      edges=[(10, 20)], held={20})
        self.assertEqual(hidden, {10})

    def test_predecessor_with_own_appearances_is_kept(self):
        """from 自己还有未来场次 ⇒ 隐藏它会吞掉真实场次 ⇒ 两行都留。"""
        hidden = ap.transfer_row_plan(rows=[10, 20],
                                      own_counts={10: 2, 20: 3},
                                      edges=[(10, 20)], held={20})
        self.assertEqual(hidden, set())

    def test_successor_without_own_appearances_is_kept(self):
        """to 自己没有未来场次 ⇒ 没有可合并的东西 ⇒ 不动。"""
        hidden = ap.transfer_row_plan(rows=[10, 20], own_counts={10: 2, 20: 0},
                                      edges=[(10, 20)], held=set())
        self.assertEqual(hidden, set())

    def test_never_hide_a_unit_in_the_current_battle(self):
        """正在打的这一关里出场的单位不隐藏（两个方向都守）。"""
        self.assertEqual(
            ap.transfer_row_plan(rows=[10, 20], own_counts={20: 3},
                                 edges=[(10, 20)], held=set(),
                                 current_roster={20}),
            set())
        self.assertEqual(
            ap.transfer_row_plan(rows=[10, 20], own_counts={20: 3},
                                 edges=[(10, 20)], held={20},
                                 current_roster={10}),
            set())

    def test_upstream_hidden_keeps_downstream_visible(self):
        """上游被隐藏时不再隐藏下游 —— 否则下游的场次会从表里消失。"""
        hidden = ap.transfer_row_plan(rows=[10, 20, 30],
                                      own_counts={20: 1, 30: 2},
                                      edges=[(10, 20), (20, 30)], held=set())
        self.assertEqual(hidden, {20})

    def test_applied_chain_hides_both_ends(self):
        """转场已发生（to 在部队里）＋ to 后面还有继承 ⇒ from 与下游都隐藏。"""
        hidden = ap.transfer_row_plan(rows=[10, 20, 30],
                                      own_counts={20: 1, 30: 2},
                                      edges=[(10, 20), (20, 30)], held={20})
        self.assertEqual(hidden, {10, 30})

    def test_accepts_mapping_edges(self):
        """边可以是 `route_transfer_edges` 的字典形态。"""
        hidden = ap.transfer_row_plan(
            rows=[10, 20], own_counts={20: 3},
            edges=[{"front": "eur", "segment": "s_40_04_eur",
                    "from": 10, "to": 20}], held=set())
        self.assertEqual(hidden, {20})


class TestCountsAndPlanTogether(unittest.TestCase):
    """数字与合并放在一起：**继承前就要显示两者之和**（用户 2026-12-07 要求）。"""

    def test_pending_row_shows_the_sum(self):
        scenario_units = {"s1": {10}, "s2": {20}, "s3": {20}, "s4": {20}}
        own = ap.count_appearances(scenario_units, player_ids={10, 20})
        counts = ap.count_appearances(scenario_units, player_ids={10, 20},
                                      upgrade_pairs=[(10, 20)])
        self.assertEqual(own, {10: 1, 20: 3})
        # 游戏算法：from 继承 to 的场次（一次性、用传播前副本）
        self.assertEqual(counts, {10: 4, 20: 3})
        hidden = ap.transfer_row_plan(rows=counts, own_counts=own,
                                      edges=[(10, 20)], held=set())
        self.assertEqual(hidden, {20})
        visible = {u: counts[u] for u in counts if u not in hidden}
        self.assertEqual(visible, {10: 4})
        self.assertEqual(visible[10], own[10] + own[20],
                         "继承前必须显示自己 + 继承对象的场次之和")


class TestRouteTransferEdgesRealSave(unittest.TestCase):
    """真实存档护栏（没有带转场边的存档 / 没有游戏包 ⇒ 跳过）。"""

    def _open(self):
        from save_modifier_core import open_save
        from tests._helpers import pick_save

        def _has_edges(info):
            if not (info.is_primary and info.campaign_id == "blitzkrieg"):
                return False
            with open_save(info.save_id) as save:
                return bool(ap.route_transfer_edges(save))

        info = pick_save(_has_edges,
                         reason="本机没有带跨 ID 转场边的存档（需要 DLC 战役）")
        return info, open_save(info.save_id)

    def _context(self, save):
        edges = ap.route_transfer_edges(save)
        rep = ap.future_appearances(save)
        _p, cdir, pids = ap._progress_context(save)
        involved = {int(e["from"]) for e in edges} | {int(e["to"]) for e in edges}
        own: dict = {}
        for sc in rep.scenarios:
            rids = ap.scenario_roster_ids(save, cdir, sc)
            for u in involved:
                if u in rids and u in pids:
                    own[u] = own.get(u, 0) + 1
        held = set()
        for u in ap._save_root_units(save):
            if isinstance(u, dict) and u.get("id") is not None:
                held.add(int(u["id"]))
        cur = set()
        if rep.current_scenario:
            cur = set(ap.scenario_roster_ids(save, cdir, rep.current_scenario)) & pids
        return edges, rep, own, held, cur

    def test_edges_are_exactly_the_pairs_behind_the_numbers(self):
        """`route_transfer_edges` 必须与 `future_appearances` 用的升级对一致。"""
        info, save = self._open()
        with save:
            edges, rep, own, _held, _cur = self._context(save)
            self.assertTrue(edges, info.save_id)
            succ: dict = {}
            for e in edges:
                succ.setdefault(int(e["from"]), set()).add(int(e["to"]))
            for u in sorted(set(own) | set(succ)):
                want = own.get(u, 0) + sum(own.get(t, 0) for t in succ.get(u, ()))
                self.assertEqual(int(rep.counts.get(u, 0)), want,
                                 "单位 %s 的剩余登场与转场边对不上" % u)

    def test_no_identity_shows_two_rows(self):
        """合并后同一身份不同时出现两行，且被合并的场次仍算在留下的那一行里。"""
        info, save = self._open()
        with save:
            edges, rep, own, held, cur = self._context(save)
            rows = {int(k) for k in rep.counts}
            hidden = ap.transfer_row_plan(rows, own, edges, held, cur)
            visible = rows - hidden
            for e in edges:
                f, t = int(e["from"]), int(e["to"])
                if own.get(t, 0) <= 0:
                    continue
                self.assertFalse(f in visible and t in visible,
                                 "%s：同一身份出现两行（%s / %s）"
                                 % (info.save_id, f, t))
                keep = f if f in visible else t
                drop = t if keep == f else f
                self.assertGreaterEqual(int(rep.counts.get(keep, 0)),
                                        own.get(drop, 0))
            for u in hidden:
                self.assertNotIn(u, cur, "正在打的这一关里的单位被隐藏了")


if __name__ == "__main__":
    unittest.main()
