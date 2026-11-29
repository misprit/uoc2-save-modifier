# -*- coding: utf-8 -*-
"""U189 护栏：战区资产的「组 ↔ 阵营」必须按 **`turn_seq`**（不是 `factions` 字典顺序）。

**曾经的 bug**（玩家实测 2026-11-28）：「修改了我方，但进游戏资产加给了敌方」。

**根因（字节码 + 实测）**：引擎读战区资产用 `self.theater_assets[self.phase]`
（`Game.get_theater_asset_uses` / `spend_theater_asset` / `theater_assets_start_turn`），
而 `Game.new` 里 `faction = self.turn_seq[phase]`
⇒ **组 i 的主人是 `turn_seq[i]`**；
修改器原来按 `factions` 的**字典顺序**认组 ⇒ 两者不一致时**认反**。

实测反例：`Moscow-Conference1-2.usg`（rostov_offensive）
`factions = [axis, soviet]`、`turn_seq = [soviet, axis]`
⇒ 第 0 组是**苏联（本地玩家）**的、第 1 组是**轴心**的
⇒ 旧写法把第 1 组当成「我方」⇒ **改我方 = 改敌方**。

**这些测试守着**

① `theater_owner_keys` 按 `turn_seq` 顺序；
② `theater_sides` 的 `key` = 该组的主人；`is_player` 按阵营判；
③ `theater_group_index(data, "player")` = **本地玩家**那一组（顺序反了也不认错）；
④ `turn_seq` 缺失 / 长度对不上 / 含未知阵营 ⇒ 退回 `factions` 顺序（**不猜**）；
⑤ 服务端 `by_group` **按组**给；`meta.player_index` 指向本地玩家那组；
⑥ 按**组下标**写盘 ⇒ 只动那一组；
⑦ 界面：页签按组下标、标签是**阵营名**、写盘 params 带组下标。
"""
from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from save_modifier_core import Catalog, CorePaths, Edit, open_save  # noqa: E402
from save_modifier_core.container import (theater_group_index,  # noqa: E402
                                          theater_owner_keys, theater_sides)
from save_modifier_web import server  # noqa: E402

from ._fixtures import make_save  # noqa: E402

WEB = REPO / "src" / "save_modifier_web" / "web"

#: **顺序相反**的局面（实测反例的形状）：
#: `factions` 的字典顺序 = [axis, soviet]，而 `turn_seq` = [soviet, axis]
#: ⇒ 第 0 组是**苏联**的、第 1 组是**轴心**的。
REVERSED = {"axis": {"deployed": False, "player": "ai"},
            "soviet": {"deployed": True, "player": "local"}}
REVERSED_SEQ = ["soviet", "axis"]

GROUPS = [
    [{"asset": "air_attack", "to_use": 1, "to_use_not_used": 0,
      "uses_total": None, "uses_turn": 1}],
    [{"asset": "long_range_recon", "to_use": 2, "to_use_not_used": 0,
      "uses_total": None, "uses_turn": 1}],
]


def battle(factions, turn_seq=None, phase=0):
    d = {"phase": phase, "factions": factions, "theater_assets": GROUPS}
    if turn_seq is not None:
        d["turn_seq"] = turn_seq
    return d


class OwnerKeysTest(unittest.TestCase):
    """①④ 组的主人按 `turn_seq`。"""

    def test_the_owner_comes_from_turn_seq(self):
        self.assertEqual(["soviet", "axis"],
                         theater_owner_keys(battle(REVERSED, REVERSED_SEQ)))

    def test_without_turn_seq_it_falls_back_to_the_dict_order(self):
        """④ 缺 `turn_seq` ⇒ 退回 `factions` 的字典顺序（**不猜**）。"""
        self.assertEqual(["axis", "soviet"],
                         theater_owner_keys(battle(REVERSED)))

    def test_a_mismatched_turn_seq_is_not_trusted(self):
        """④ 长度对不上 ⇒ 退回字典顺序（**不猜**）。"""
        self.assertEqual(["axis", "soviet"],
                         theater_owner_keys(battle(REVERSED, ["soviet"])))

    def test_an_unknown_faction_in_turn_seq_is_not_trusted(self):
        """④ `turn_seq` 里有未知阵营 ⇒ 退回字典顺序。"""
        self.assertEqual(["axis", "soviet"],
                         theater_owner_keys(battle(REVERSED, ["soviet", "nobody"])))


class SidesTest(unittest.TestCase):
    """②③ 组 ↔ 阵营的对应关系。"""

    def test_each_group_reports_its_real_owner(self):
        sides = theater_sides(battle(REVERSED, REVERSED_SEQ))
        self.assertEqual(["soviet", "axis"], [s["key"] for s in sides])
        self.assertEqual([0, 1], [s["index"] for s in sides])

    def test_the_human_side_is_flagged_by_its_faction(self):
        """`is_player` 看的是**那个阵营**是不是 `player: local`。"""
        sides = theater_sides(battle(REVERSED, REVERSED_SEQ))
        self.assertTrue(sides[0]["is_player"], "第 0 组是苏联（本地玩家）")
        self.assertFalse(sides[1]["is_player"], "第 1 组是轴心（电脑）")

    def test_the_player_group_is_the_human_one_even_when_the_order_flips(self):
        """③ **顺序反了也不认错** —— 这一条就是那个玩家 bug 的护栏。"""
        d = battle(REVERSED, REVERSED_SEQ)
        self.assertEqual(0, theater_group_index(d, "player"),
                         "「玩家那一方」认成了轴心那组 ⇒ 改我方 = 改敌方")
        self.assertEqual(1, theater_group_index(d, "opponent"))


class ServerDataTest(unittest.TestCase):
    """⑤ 服务端按组给数据。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="u189_faction_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.save_path = make_save(
            self.tmp / "s.usg",
            battle_overrides={"phase": 0, "factions": REVERSED,
                              "turn_seq": REVERSED_SEQ,
                              "theater_assets": GROUPS})
        self.paths = CorePaths.discover()
        self.catalog = Catalog(self.paths)

    def _save(self):
        return open_save(str(self.save_path), self.paths)

    def test_the_meta_points_at_the_human_group(self):
        with self._save() as save:
            _u, meta = server._theater_universe_of(save, self.catalog)
        self.assertEqual(0, meta["player_index"])
        self.assertEqual(1, meta["opponent_index"])
        self.assertEqual(["soviet", "axis"],
                         [s["key"] for s in meta["sides"]],
                         "阵营名按组给 ⇒ 顺序反了也会标对")

    def test_the_candidates_are_given_per_group(self):
        """`by_group` —— 每组一份（界面按组下标寻址的依据）。"""
        with self._save() as save:
            universe, _meta = server._theater_universe_of(save, self.catalog)
        item = next(x for x in universe if x["asset"] == "air_attack")
        self.assertEqual(2, len(item["by_group"]))
        self.assertTrue(item["by_group"][0]["in"], "第 0 组才有 air_attack")
        self.assertFalse(item["by_group"][1]["in"],
                         "第 1 组不该有 air_attack")

    def test_writing_by_group_index_only_touches_that_group(self):
        """⑥ 按组下标写盘 ⇒ 只动那一组。"""
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.theater_asset("air_attack", to_use=0, side="0")],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            data = yaml.safe_load(zf.read("games/avalanche/main.yml"))
        self.assertEqual(0, data["theater_assets"][0][0]["to_use"])
        self.assertEqual(2, data["theater_assets"][1][0]["to_use"],
                         "第 1 组被误改了")


class FrontendTest(unittest.TestCase):
    """⑦ 界面：按阵营显示、按组下标寻址。"""

    @classmethod
    def setUpClass(cls):
        cls.html = io.open(os.path.join(WEB, "index.html"),
                           encoding="utf-8", newline="").read()

    def test_the_tabs_use_the_group_index(self):
        self.assertIn("(sd.index===curSide ? \"on\" : \"\")", self.html)
        self.assertIn("pickTheaterSide(' + sd.index + ')", self.html)
        self.assertNotIn('sd.is_player ? "player" : "opponent"', self.html,
                         "页签还在用 is_player 布尔 ⇒ hotseat 两个页签会折叠成一个")

    def test_the_tabs_are_labelled_by_faction(self):
        """页签**一律用阵营名**，不再出现「你这一方 / 对手那一方」。"""
        self.assertIn("facCn(k)", self.html)
        self.assertNotIn('L("你这一方")', self.html,
                         "战区资产页还在说「你这一方」⇒ 会认错边")
        self.assertNotIn('L("对手那一方")', self.html,
                         "战区资产页还在说「对手那一方」⇒ 会认错边")

    def test_the_write_target_is_the_group_index(self):
        """写盘 params 带**组下标** ⇒ 显示的那组 = 写进的那组。"""
        self.assertIn("side:String(theaterSide())", self.html)

    def test_the_values_come_from_the_same_group(self):
        self.assertIn("meta.groups[idx]", self.html,
                      "取值没按组下标 ⇒ 显示的可能不是要写的那一组")
        self.assertIn("u.by_group[idx]", self.html)


if __name__ == "__main__":
    unittest.main()
