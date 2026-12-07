# -*- coding: utf-8 -*-
"""路线路图（玩家指定路线）的纯逻辑单测。

口径（用户 2026-12-06 拍板）：
  * 不写回存档，只用于统计；
  * 允许选**当前不可选**的路线，但图上**标红**（带原因）；
  * 逐战线各选一条；跨战线门槛只提示；
  * 同一终点多前驱时，在**分叉处二选一**。
"""

from __future__ import annotations

import unittest

from save_modifier_core.routes import (REASON_NOT_OFFERED, REASON_SEGMENT,
                                       REASON_TOKEN, front_graph, future_nodes,
                                       route_graph, route_to,
                                       start_has_next_conference)

# 轨道图形状与真实数据一致：会议 → {前一段: {default_segment, alternatives}}
TRACKS = {
    "c1": {"s0": {"default_segment": "s1", "alternatives": []}},
    "c2": {"s1": {"default_segment": "s2", "alternatives": [
        {"segment": "s2b", "cost": 0, "tokens": [["sc1", "tk"]]},
        {"segment": "s2c", "cost": 50, "tokens": [["sc2", "tk2"]]},
    ]}},
    "c3": {
        "s2": {"default_segment": "s3", "alternatives": []},
        # 与 s2 **汇聚**到同一个 s3 ⇒ 分叉
        "s2b": {"default_segment": "s3", "alternatives": []},
        "s2c": {"default_segment": "s3c", "alternatives": []},
    },
    "c4": {"s3": {"default_segment": "s4", "alternatives": []},
           "s3c": {"default_segment": "s4c", "alternatives": []}},
}


def _edge(graph, frm, to):
    for e in graph["edges"]:
        if e["from"] == frm and e["to"] == to:
            return e
    raise AssertionError("没有边 %s → %s：%r" % (frm, to, graph["edges"]))


class TestRouteGraph(unittest.TestCase):
    def test_nodes_and_conferences(self):
        g = route_graph(TRACKS, "s0")
        self.assertEqual(g["start"], "s0")
        self.assertEqual(g["conferences"], ["c1", "c2", "c3", "c4"])
        for seg in ("s0", "s1", "s2", "s2b", "s2c", "s3", "s3c", "s4", "s4c"):
            self.assertIn(seg, g["nodes"], g["nodes"])

    def test_default_edge_is_always_available(self):
        g = route_graph(TRACKS, "s0")
        e = _edge(g, "s0", "s1")
        self.assertEqual(e["kind"], "default")
        self.assertTrue(e["available"])
        self.assertIsNone(e["reason"])
        self.assertEqual(e["conference"], "c1")

    def test_free_and_paid_branches_carry_cost_and_tokens(self):
        g = route_graph(TRACKS, "s0")
        free = _edge(g, "s1", "s2b")
        paid = _edge(g, "s1", "s2c")
        self.assertEqual((free["kind"], free["cost"]), ("free", 0))
        self.assertEqual((paid["kind"], paid["cost"]), ("paid", 50))
        self.assertEqual(free["tokens"], (("sc1", "tk"),))
        self.assertEqual(paid["tokens"], (("sc2", "tk2"),))

    def test_blocked_branch_is_kept_but_marked(self):
        """不可选的路线**也要在图上**（标红 + 原因），不能直接消失。"""
        g = route_graph(TRACKS, "s0", gate=lambda alt: REASON_TOKEN)
        e = _edge(g, "s1", "s2b")
        self.assertFalse(e["available"])
        self.assertEqual(e["reason"], REASON_TOKEN)

    def test_segment_gate_reason_is_preserved(self):
        g = route_graph(TRACKS, "s0", gate=lambda alt: REASON_SEGMENT)
        self.assertEqual(_edge(g, "s1", "s2c")["reason"], REASON_SEGMENT)

    def test_only_the_last_available_free_branch_is_offered(self):
        """游戏 `get_front_plans` 循环不 break ⇒ 同轨只提供**最后一个**免费分支。"""
        tracks = {"c1": {"s0": {"default_segment": "s1", "alternatives": [
            {"segment": "a", "cost": 0, "tokens": []},
            {"segment": "b", "cost": 0, "tokens": []},
        ]}}}
        g = route_graph(tracks, "s0")
        self.assertTrue(_edge(g, "s0", "b")["available"])
        earlier = _edge(g, "s0", "a")
        self.assertFalse(earlier["available"])
        self.assertEqual(earlier["reason"], REASON_NOT_OFFERED)

    def test_dead_end_stops_the_graph(self):
        """某个前段在下一场会议没有轨道 ⇒ 那条路终止（游戏 `get_plan_segment` None）。"""
        tracks = {
            "c1": {"s0": {"default_segment": "s1", "alternatives": []}},
            "c2": {"sX": {"default_segment": "s2", "alternatives": []}},
        }
        g = route_graph(tracks, "s0")
        self.assertEqual(g["nodes"], ["s0", "s1"])
        self.assertEqual(len(g["edges"]), 1)

    def test_start_none_uses_the_first_track(self):
        tracks = {"c1": {"sA": {"default_segment": "s1", "alternatives": []}}}
        g = route_graph(tracks, None)
        self.assertIsNone(g["start"])
        self.assertIn("s1", g["nodes"])

    def test_unknown_start_yields_empty_graph(self):
        g = route_graph(TRACKS, "不存在的段")
        self.assertEqual(g["nodes"], [])
        self.assertEqual(g["edges"], [])


class TestRouteTo(unittest.TestCase):
    def test_single_predecessor_is_automatic(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "s2")
        self.assertTrue(r["complete"])
        self.assertIsNone(r["pending"])
        self.assertEqual(r["route"], ["s0", "s1", "s2"])
        self.assertEqual([e["to"] for e in r["edges"]], ["s1", "s2"])

    def test_fork_returns_pending_candidates(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "s3")
        self.assertFalse(r["complete"])
        self.assertIsNotNone(r["pending"])
        self.assertEqual(r["pending"]["segment"], "s3")
        self.assertEqual(sorted(c["from"] for c in r["pending"]["candidates"]),
                         ["s2", "s2b"])

    def test_choice_resolves_the_fork(self):
        g = route_graph(TRACKS, "s0")
        first = route_to(g, "s3")
        r = route_to(g, "s3", choices={first["pending"]["key"]: "s2b"})
        self.assertTrue(r["complete"])
        self.assertEqual(r["route"], ["s0", "s1", "s2b", "s3"])

    def test_choice_must_be_one_of_the_candidates(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "s3")
        bad = route_to(g, "s3", choices={r["pending"]["key"]: "s4"})
        self.assertFalse(bad["complete"])
        self.assertEqual(bad["error"], "bad_choice")

    def test_unknown_target(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "不存在")
        self.assertFalse(r["complete"])
        self.assertEqual(r["error"], "unknown_target")

    def test_target_is_the_start(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "s0")
        self.assertTrue(r["complete"])
        self.assertEqual(r["route"], ["s0"])
        self.assertEqual(r["edges"], [])

    def test_every_node_is_reachable_from_the_start(self):
        g = route_graph(TRACKS, "s0")
        for node in g["nodes"]:
            if node == g["start"]:
                continue
            # 遇到分叉就选第一个候选，**累积**选择直到走通
            choices: dict[str, str] = {}
            r = route_to(g, node, choices=choices)
            guard = 0
            while not r["complete"] and r["pending"] and guard < 10:
                cands = r["pending"]["candidates"]
                choices[r["pending"]["key"]] = cands[0]["from"]
                r = route_to(g, node, choices=choices)
                guard += 1
            self.assertTrue(r["complete"], "%s 走不通：%r" % (node, r))
            self.assertEqual(r["route"][0], g["start"])
            self.assertEqual(r["route"][-1], node)

    def test_route_edges_follow_consecutive_conferences(self):
        g = route_graph(TRACKS, "s0")
        r = route_to(g, "s4c", choices={})
        self.assertTrue(r["complete"], r)
        confs = [e["conference"] for e in r["edges"]]
        idx = [g["conferences"].index(c) for c in confs]
        self.assertEqual(idx, list(range(idx[0], idx[0] + len(idx))))


class TestFrontGraphEndOfCampaign(unittest.TestCase):
    """战役打到终点（起点后面没有会议）⇒ 画**整条战线**（`full=True`）。

    用户 2026-12-07 口径：「全部战役都打完的完结存档你也应该能显示出来路线图」——
    原来 `route_graph` 在起点不在任何会议里时直接返回空图 ⇒ 前端一条战线都不画。
    """

    def test_start_without_next_conference_draws_the_whole_front(self):
        g = front_graph(TRACKS, "s4")          # s4 后面没有会议了
        self.assertTrue(g.get("full"))
        self.assertIsNone(g["start"])
        self.assertEqual(g.get("start_missing"), "s4")
        for seg in ("s1", "s2", "s2b", "s2c", "s3", "s3c", "s4", "s4c"):
            self.assertIn(seg, g["nodes"], g["nodes"])

    def test_normal_start_is_unchanged(self):
        g = front_graph(TRACKS, "s2")
        self.assertFalse(g.get("full"))
        self.assertEqual(g["start"], "s2")
        self.assertNotIn("s1", g["nodes"], "正常起点只画往后，不画历史")

    def test_route_to_still_works_on_a_full_graph(self):
        """整图上照样能倒推路线（分叉处按候选二选一，与正常图同一套）。"""
        g = front_graph(TRACKS, "s4")
        choices: dict[str, str] = {}
        r = route_to(g, "s4", choices=choices)
        guard = 0
        while not r["complete"] and r["pending"] and guard < 10:
            choices[r["pending"]["key"]] = r["pending"]["candidates"][0]["from"]
            r = route_to(g, "s4", choices=choices)
            guard += 1
        self.assertTrue(r["complete"], r)
        self.assertEqual(r["route"][-1], "s4")

    def test_start_has_next_conference(self):
        self.assertTrue(start_has_next_conference(TRACKS, "s3"))
        self.assertFalse(start_has_next_conference(TRACKS, "s4"))

    def test_future_nodes_from_now(self):
        g = route_graph(TRACKS, "s0")
        self.assertEqual(future_nodes(g, "s3"), {"s3", "s4"})
        self.assertEqual(future_nodes(g, "s2c"), {"s2c", "s3c", "s4c"})
        self.assertEqual(future_nodes(g, "s4"), {"s4"})
        self.assertEqual(future_nodes(g, None), set())


if __name__ == "__main__":
    unittest.main()
