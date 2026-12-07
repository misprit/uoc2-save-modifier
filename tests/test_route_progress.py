"""路线路图的**进度 / 已登场 / 标红候选** —— 核心库只读层。

背景（用户 2026-12-07 要求）：
  1. 图上看不出「打了哪些关卡、现在在哪」—— 尤其一节里有好几关时；
  2. 登场表只有「剩余登场次数」，要看「已登场次数」（**含当前正在打的这一关**）；
  3. 「本关出场、之后不再登场」的单位要标红（提醒拆特种兵 / 回收兵力）。

口径（用户逐条拍板）：
  * `games/<场景>/` = **已开始**（含当前战斗）⇒ 状态要再对上 `in_state.scenario`；
  * 已登场次数 = 按关卡数 + **已打段**的升级顺延（与剩余登场同口径）；
  * 标红候选 = 当前关卡名册(玩家) ∩ 存档根 `units.yml`（现存）。

本文件测**纯逻辑**（合成夹具，任何机器都能跑）＋ 一组**真实存档**护栏
（没有合适的存档 / 没有游戏 ⇒ 跳过，不是失败）。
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


class FakeSave:
    """只读存档替身：`root_main()` / `list_names()` / `read_yaml()` / `root_units()`。"""

    def __init__(self, main=None, entries=None, root_units=None):
        self._main = dict(main or {})
        self._e = dict(entries or {})
        self._ru = list(root_units or [])

    def root_main(self):
        return self._main

    def list_names(self):
        return list(self._e)

    def read_yaml(self, name, default=None):
        return self._e.get(name, default)

    def root_units(self):
        return self._ru


class TestProgressPure(unittest.TestCase):
    """纯逻辑：进度字段与关卡状态。"""

    def _save(self):
        return FakeSave(
            main={"campaign_id": "west",
                  "in_state": {
                      "scenario": "bocage",
                      "segment_finished": False,
                      "completed": False,
                      "lost_scenario": None,
                      "fronts": {
                          "france": {"segment": "s_44_05_france",
                                     "situation_idx": 2,
                                     "played_segments": ["s_44_05_france"]},
                          "italy": {"segment": "s_44_05_italy",
                                    "played_segments": []},
                      }}},
            entries={"games/overlord/main.yml": {},
                     "games/bocage/main.yml": {},
                     "games/tunis/main.yml": {},
                     "document/main.yml": {}},
        )

    def test_campaign_progress_fields(self):
        p = ap.campaign_progress(self._save())
        self.assertEqual(p["current_scenario"], "bocage")
        self.assertFalse(p["segment_finished"])
        self.assertFalse(p["completed"])
        self.assertIsNone(p["lost_scenario"])
        fr = p["fronts"]["france"]
        self.assertEqual(fr["segment"], "s_44_05_france")
        self.assertEqual(fr["situation_idx"], 2)
        self.assertEqual(fr["played_segments"], ["s_44_05_france"])
        # 没给 situation_idx ⇒ None（不是 0）
        self.assertIsNone(p["fronts"]["italy"]["situation_idx"])

    def test_started_scenarios_from_games_dirs(self):
        self.assertEqual(sorted(ap.started_scenarios(self._save())),
                         ["bocage", "overlord", "tunis"])

    def test_scenario_status_current_and_started(self):
        st = ap.scenario_status(self._save())
        self.assertEqual(st["bocage"], "current", "当前战斗算「进行中」")
        self.assertEqual(st["overlord"], "started")
        self.assertEqual(st["tunis"], "started")
        self.assertEqual(sum(1 for v in st.values() if v == "current"), 1)

    def test_not_in_battle_has_no_current(self):
        save = FakeSave(
            main={"campaign_id": "west",
                  "in_state": {"scenario": None, "segment_finished": True,
                               "fronts": {"france": {"segment": "s_a",
                                                     "situation_idx": 3,
                                                     "played_segments": ["s_a"]}}}},
            entries={"games/overlord/main.yml": {}})
        st = ap.scenario_status(save)
        self.assertNotIn("current", st.values())
        self.assertEqual(ap.campaign_progress(save)["current_scenario"], None)

    def test_progress_degrades_on_garbage(self):
        """`in_state` 不是映射 / 存档没有 `root_main` ⇒ 不抛异常。"""
        save = FakeSave(main={"in_state": "坏数据"}, entries={})
        p = ap.campaign_progress(save)
        self.assertEqual(p["fronts"], {})
        self.assertIsNone(p["current_scenario"])
        self.assertEqual(ap.started_scenarios(save), [])


class TestProgressRealSave(unittest.TestCase):
    """真实存档护栏（没有合适的存档 ⇒ 跳过）。"""

    def _open(self, predicate, reason):
        from save_modifier_core import open_save
        from tests._helpers import pick_save

        info = pick_save(predicate, reason=reason)
        return info, open_save(str(info.path))

    def test_in_battle_invariants(self):
        """在战斗中的战役存档：位置 / 状态 / 已登场 / 标红候选 四条不变量。"""
        info, save = self._open(
            lambda i: bool(i.is_primary and i.campaign_id and i.scenario),
            "本机没有在战斗中的战役存档")
        with save:
            prog = ap.campaign_progress(save)
            st = ap.scenario_status(save)
            self.assertEqual(prog["current_scenario"], info.scenario)
            self.assertEqual(st.get(info.scenario), "current")
            self.assertEqual(sum(1 for v in st.values() if v == "current"), 1,
                             "有且只有当前这一关是「进行中」")

            # 段内位置：`situation_idx` 指向的那一步必须装着当前关卡
            main = save.root_main() or {}
            in_state = main.get("in_state") or {}
            front = str(in_state.get("front") or "")
            if front and front in prog["fronts"]:
                seg = prog["fronts"][front]["segment"]
                idx = prog["fronts"][front]["situation_idx"]
                steps = (ap._save_front_segments(save, front) or {}).get(str(seg))
                if steps and idx is not None and not prog["segment_finished"]:
                    flat = [str(x) for x in (steps[idx] or ())]
                    self.assertIn(info.scenario, flat,
                                  "situation_idx=%d 那一步里没有当前关卡 %s"
                                  % (idx, info.scenario))

            # 本关出场的现存单位 ⇒ 已登场至少 1 次（当前战斗算已登场）
            cur = ap.current_scenario_player_units(save)
            past = ap.past_appearances(save)
            for uid in cur:
                self.assertGreaterEqual(
                    past.get(int(uid), 0), 1,
                    "单位 %s 本关出场却「已登场 0 次」" % uid)
            for uid, n in past.items():
                self.assertGreaterEqual(int(n), 0)

    def test_not_in_battle_has_no_warn_candidates(self):
        info, save = self._open(
            lambda i: bool(i.is_primary and i.campaign_id and not i.scenario),
            "本机没有不在战斗中的战役存档")
        with save:
            prog = ap.campaign_progress(save)
            self.assertIsNone(prog["current_scenario"])
            self.assertEqual(ap.current_scenario_player_units(save), set())


if __name__ == "__main__":
    unittest.main()
