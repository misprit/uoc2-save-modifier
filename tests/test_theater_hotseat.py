# -*- coding: utf-8 -*-
"""U153：护栏 —— hotseat（双 `player: local`）的第二方战区资产**必须可达**。

**曾经的 bug**：`theater_group_index()` 靠 `is_player` 布尔去找「对手那一方」
⇒ hotseat 里**两边都是玩家** ⇒ 找不到 ⇒ 退回第 0 组
⇒ 两个页签都改第 0 组（**改错条目**），第二方那组永远改不到。

**这些测试守着**

① 双 local：`player` ⇒ 第 0 组、`opponent` ⇒ 第 1 组（**两者不重合**）；
② 玩家那一方在下标 1 时（`factions` 顺序颠倒）也照样分得开；
③ 正常存档（local / ai）的老行为**不变**；
④ 界面页签按**组下标**对齐（不再用 `is_player` 布尔）；
⑤ 双 local 时页签用**阵营名**（两个「你这一方」没法分）。
"""

import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_SRC = os.path.join(REPO, "src")
WEB = os.path.join(REPO, "src", "save_modifier_web", "web")
if REPO_SRC not in sys.path:
    sys.path.insert(0, REPO_SRC)

from save_modifier_core import Catalog, CorePaths, Edit, open_save  # noqa: E402
from save_modifier_core.container import theater_group_index  # noqa: E402
from save_modifier_web import server  # noqa: E402

from ._fixtures import make_save  # noqa: E402

#: hotseat：**两边都是玩家**
HOTSEAT = {"allies": {"deployed": True, "player": "local"},
           "soviet": {"deployed": True, "player": "local"}}

#: hotseat 的另一种局面：**当前行动方在下标 1**（`phase = 1`）
#: ⇒ 高亮要跟着走，但两组**仍然不能重合**。
#: ⚠️ 双 local 时「玩家那一方」永远是**第一个 local**（下标 0），
#:    所以「把玩家那一方放到下标 1」在双 local 下**不存在** ——
#:    那种局面（local + ai，local 在下标 1）由 `test_theater_sides.py` 覆盖。
HOTSEAT_PHASE1 = {"allies": {"deployed": True, "player": "local"},
                   "soviet": {"deployed": True, "player": "local"}}

#: 正常存档：玩家 local / 对手 ai
NORMAL = {"allies": {"deployed": True, "player": "local"},
          "axis": {"deployed": False, "player": "ai"}}

#: 两边都是 ai（观战 / 合成夹具）⇒ 也不能让 player 与 opponent 重合
BOTH_AI = {"allies": {"deployed": True, "player": "ai"},
           "axis": {"deployed": False, "player": "ai"}}

GROUPS = [
    [{"asset": "air_attack", "to_use": 1, "to_use_not_used": 0,
      "uses_total": 5, "uses_turn": 1}],
    [{"asset": "long_range_recon", "to_use": 2, "to_use_not_used": 1,
      "uses_total": 3, "uses_turn": 2}],
]


def battle(factions, phase=0):
    return {"phase": phase, "factions": factions, "theater_assets": GROUPS}


class HotseatGroupIndexTest(unittest.TestCase):
    """① 后端：双 local 时两侧的组**不重合**。"""

    def test_both_local_sides_get_different_groups(self):
        d = battle(HOTSEAT)
        self.assertEqual(0, theater_group_index(d, "player"))
        self.assertEqual(1, theater_group_index(d, "opponent"),
                         "双 local 时对手那一方仍是第 0 组 ⇒ 第二方改不到")

    def test_the_current_side_may_be_the_second_one(self):
        """当前行动方在下标 1 时，两组**仍然不重合**（高亮走的是 phase）。"""
        d = battle(HOTSEAT_PHASE1, phase=1)
        self.assertEqual(1, theater_group_index(d, "current"))
        self.assertEqual(0, theater_group_index(d, "player"))
        self.assertEqual(1, theater_group_index(d, "opponent"))

    def test_a_normal_save_keeps_the_old_behaviour(self):
        """③ 正常存档（local / ai）的老行为**一个字都不能变**。"""
        d = battle(NORMAL)
        self.assertEqual(0, theater_group_index(d, "player"))
        self.assertEqual(1, theater_group_index(d, "opponent"))
        self.assertEqual(0, theater_group_index(d, "current"))

    def test_two_ai_sides_do_not_collapse_into_one_group(self):
        d = battle(BOTH_AI)
        self.assertNotEqual(theater_group_index(d, "player"),
                            theater_group_index(d, "opponent"))

    def test_a_number_addresses_the_group_directly(self):
        """数字 side = 组下标（给外部 GUI 一个无歧义的寻址方式）。"""
        d = battle(HOTSEAT)
        self.assertEqual(1, theater_group_index(d, "1"))
        self.assertEqual(0, theater_group_index(d, "0"))
        self.assertEqual(1, theater_group_index(d, 1))

    def test_an_out_of_range_number_does_not_guess(self):
        d = battle(HOTSEAT)
        self.assertEqual(0, theater_group_index(d, "7"))


class HotseatServerDataTest(unittest.TestCase):
    """② 服务端给的两侧数据必须是**两组不同的东西**。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="u153_hotseat_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.save_path = make_save(
            self.tmp / "s.usg",
            battle_overrides={"phase": 0, "factions": HOTSEAT,
                              "theater_assets": GROUPS})
        self.paths = CorePaths.discover()
        self.catalog = Catalog(self.paths)

    def _save(self):
        return open_save(str(self.save_path), self.paths)

    def test_the_two_sides_carry_different_assets(self):
        with self._save() as save:
            mine = server._theater_assets_of(save, "player")
            theirs = server._theater_assets_of(save, "opponent")
        self.assertEqual(["air_attack"], [a["asset"] for a in mine])
        self.assertEqual(["long_range_recon"], [a["asset"] for a in theirs],
                         "两侧拿到的是同一组 ⇒ hotseat 的第二方不可达")

    def test_the_meta_points_at_two_different_groups(self):
        with self._save() as save:
            _u, meta = server._theater_universe_of(save, self.catalog)
        self.assertNotEqual(meta["player_index"], meta["opponent_index"],
                            "player_index 与 opponent_index 重合 ⇒ 两个页签指向同一组")
        self.assertEqual(0, meta["player_index"])
        self.assertEqual(1, meta["opponent_index"])

    def test_editing_the_second_side_only_touches_the_second_group(self):
        """③ 改「另一方」⇒ 只动第 1 组（第一方一个字节都不能动）。"""
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.theater_asset("long_range_recon", to_use=0,
                                    side="opponent")],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            data = yaml.safe_load(zf.read("games/avalanche/main.yml"))
        self.assertEqual(1, data["theater_assets"][0][0]["to_use"],
                         "第一方那组被误改了")
        self.assertEqual(0, data["theater_assets"][1][0]["to_use"])


class HotseatFrontendTest(unittest.TestCase):
    """④⑤ 界面：页签按组下标对齐；标签**一律用阵营名**（U189）。"""

    @classmethod
    def setUpClass(cls):
        cls.html = io.open(os.path.join(WEB, "index.html"),
                           encoding="utf-8", newline="").read()

    def test_the_tabs_are_aligned_by_group_index(self):
        """页签按**组下标**对齐（U189：页签直接用 `sd.index`，不再绕 player/opponent）。"""
        self.assertIn('(sd.index===curSide ? "on" : "")', self.html)
        self.assertIn("pickTheaterSide(' + sd.index + ')", self.html)
        self.assertNotIn('sd.is_player ? "player" : "opponent"', self.html,
                         "页签还在用 is_player 布尔 ⇒ hotseat 两个页签会折叠成一个")

    def test_the_selected_side_is_the_group_index_itself(self):
        """U189：选中项就是**组下标** ⇒ 写盘目标 = 看到的那一组。"""
        self.assertIn('SEL.theaterSide = (typeof idx==="number") ? idx : 0;',
                      self.html)
        self.assertIn("side:String(theaterSide())", self.html,
                      "写盘没带组下标 ⇒ 写盘目标可能与看到的那组不是同一组")

    def test_both_local_tabs_use_the_faction_name(self):
        """页签**一律用阵营名**（U189：不再显示「你这一方 / 对手那一方」）。"""
        self.assertIn("facCn(k)", self.html,
                      "页签不用阵营名 ⇒ 分不清是哪一边")
        self.assertNotIn('L("你这一方")', self.html,
                         "战区资产页还在说「你这一方」⇒ hotseat 下会认错边")
