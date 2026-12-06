"""U201：「单位后续还会登场几次」—— 核心库只读层。

背景（研究文档 §27~§30）：
  玩家在游戏里只能看到「历史线」的单位剩余出场次数（游戏自己的
  `Campaign._find_unit_appearances` ⇒ 界面上的「剩余场景」）。
  我们要把它做成**核心库的正式只读 API**，口径**严格复刻**游戏那个，
  作为后续扩展（分支/变体）的地基。

口径（游戏 `campaign.py:725` 字节码实证）：
  * 沿每条战线的 `default_segment` 链走（**永不进 `alternatives`**）；
  * 排除**已通过场景**与**当前场景**；
  * 只算**玩家阵营**的单位；
  * 场景名册 = `units.yml` + `enroute_units.yml` + `prepositioned_assets.yml`
    （游戏 `_load_scenario_unit_ids` 的口径）；
  * 段级单位升级传播（`segments/*/unit_types.yml` 的 **int → int**）。

⚠️ **玩家阵营不能猜** —— 实测存档里 `player_faction`：
   west=allies，而 barbarossa/stalingrad/blitzkrieg=**axis**
   ⇒ 权威来源 = 存档 `document/main.yml` 的 `player_faction`。

本文件测**纯逻辑**（用合成夹具，不依赖游戏安装）⇒ 任何机器都能跑。
与真实游戏的一致性由 `tests/test_appearances_real.py` 负责。
"""

from __future__ import annotations

import unittest

from save_modifier_core import appearances as ap


class TestSegmentChain(unittest.TestCase):
    """沿 `default_segment` 链走（不进 `alternatives`）。"""

    def test_chain_follows_default_segment(self):
        """会议序列 → 段序列，每段取 `tracks` 里第一个 `default_segment`。"""
        tracks = {
            "c_01": {"s_00": {"default_segment": "s_01", "alternatives": []}},
            "c_02": {"s_01": {"default_segment": "s_02",
                              "alternatives": [{"segment": "s_02_alt"}]}},
            "c_03": {"s_02": {"default_segment": "s_03", "alternatives": []}},
        }
        chain = ap.segment_chain(tracks, start_segment=None)
        self.assertEqual(chain, ["s_01", "s_02", "s_03"])

    def test_chain_starts_after_current_segment(self):
        """当前段之后才开始 ⇒ 当前段**自己不在链里**（游戏口径：当前场景单独排除）。"""
        tracks = {
            "c_01": {"s_00": {"default_segment": "s_01", "alternatives": []}},
            "c_02": {"s_01": {"default_segment": "s_02", "alternatives": []}},
        }
        chain = ap.segment_chain(tracks, start_segment="s_01")
        self.assertEqual(chain, ["s_02"])

    def test_chain_never_takes_alternatives(self):
        """备选段（`alternatives`）**不进链** —— 这是游戏「只显示历史线」的机制。"""
        tracks = {
            "c_01": {"s_00": {"default_segment": "s_01",
                              "alternatives": [{"segment": "s_01_alt"}]}},
            "c_02": {"s_01": {"default_segment": "s_02", "alternatives": []}},
        }
        chain = ap.segment_chain(tracks, start_segment=None)
        self.assertNotIn("s_01_alt", chain)

    def test_chain_without_current_segment_starts_from_beginning(self):
        """没有当前段（战役刚开始）⇒ 从第一场会议开始。"""
        tracks = {
            "c_01": {"start": {"default_segment": "s_01", "alternatives": []}},
        }
        self.assertEqual(ap.segment_chain(tracks, start_segment=None), ["s_01"])

    def test_chain_stops_when_no_default_segment(self):
        tracks = {"c_01": {"s_00": {"alternatives": []}}}
        self.assertEqual(ap.segment_chain(tracks, start_segment=None), [])

    def test_chain_key_is_previous_segment(self):
        """⚠️ **轨道键 = 前一段**（游戏包实测：会议 `c_40_04` 的轨道键是
        `s_39_09_eur`，即上一场会议走到的段），值里的 `default_segment`
        才是**这一段**。

        ⇒ 推进方式是「**在会议里按当前段查轨道 → 取 default_segment**」，
        **不是**「每场会议取第一条轨道」。

        这个写错时：blitzkrieg 存档对照会 **0/115** 全错。
        """
        tracks = {
            "c_01": {"start": {"default_segment": "s_01", "alternatives": []}},
            # 轨道键是 s_01（上一段）⇒ default 是 s_02
            "c_02": {"s_01": {"default_segment": "s_02", "alternatives": []}},
            # 轨道键是 s_02 ⇒ default 是 s_03
            "c_03": {"s_02": {"default_segment": "s_03", "alternatives": []}},
        }
        self.assertEqual(ap.segment_chain(tracks, start_segment=None),
                         ["s_01", "s_02", "s_03"])

    def test_chain_skips_conference_without_current_key(self):
        """当前段在**后一场**会议的轨道键里 ⇒ 前面的会议跳不过去。

        游戏 `get_front_future_segments` 是**先定位**「轨道键含当前段的
        那场会议」，再从那里往后推 —— 不是从第一场开始。
        """
        tracks = {
            "c_01": {"start": {"default_segment": "s_01", "alternatives": []}},
            "c_02": {"s_09": {"default_segment": "s_99", "alternatives": []}},
            "c_03": {"s_01": {"default_segment": "s_02", "alternatives": []}},
        }
        self.assertEqual(ap.segment_chain(tracks, start_segment="s_01"),
                         ["s_02"])

    def test_chain_stops_when_cannot_continue(self):
        """接不上就**终止**（游戏 `get_plan_segment` 返回 None ⇒ `return`
        整个生成器），不是跳过继续。"""
        tracks = {
            "c_01": {"start": {"default_segment": "s_01", "alternatives": []}},
            "c_02": {"s_01": {"default_segment": "s_02", "alternatives": []}},
            # 轨道键是 s_05（接不上 s_02）⇒ 链到此为止
            "c_03": {"s_05": {"default_segment": "s_06", "alternatives": []}},
        }
        self.assertEqual(ap.segment_chain(tracks, start_segment=None),
                         ["s_01", "s_02"])


class TestRosterUnits(unittest.TestCase):
    """场景名册 = 三个文件（游戏 `_load_scenario_unit_ids` 的口径）。"""

    def test_collects_from_three_files(self):
        units = [
            {"id": 1, "type": "us_inf_42"},
            {"id": 2, "type": "us_arm_42"},
        ]
        enroute = [
            {"unit": {"id": 3, "type": "us_inf_42"}, "turn": 2},
        ]
        assets = [
            {"unit": {"id": 4, "type": "us_arm_42"}, "type": "bb"},
        ]
        got = ap.roster_unit_ids(units, enroute, assets)
        self.assertEqual(got, {1, 2, 3, 4})

    def test_deduplicates(self):
        units = [{"id": 1}, {"id": 1}]
        enroute = [{"unit": {"id": 1}}]
        self.assertEqual(ap.roster_unit_ids(units, enroute, []), {1})

    def test_ignores_malformed_entries(self):
        """坏条目不能把整个名册搞崩。"""
        units = [{"id": 1}, "不是字典", {"没有 id": 1}]
        enroute = [{"没有 unit": 1}, {"unit": "不是字典"}, {"unit": {"id": 5}}]
        self.assertEqual(ap.roster_unit_ids(units, enroute, []), {1, 5})


class TestUnitUpgrades(unittest.TestCase):
    """段级单位升级传播（只认 int → int）。"""

    def test_int_to_int_pairs(self):
        mapping = {98: 281, "ger_inf_39": "ger_inf_40"}
        self.assertEqual(ap.unit_upgrade_pairs(mapping), [(98, 281)])

    def test_string_keys_ignored(self):
        """`unit_types.yml` 里 `ger_inf_39: ger_inf_40` 这种**字符串键不参与**
        （游戏字节码：两边都必须是 int）。"""
        self.assertEqual(ap.unit_upgrade_pairs({"a": "b"}), [])

    def test_mixed_values_ignored(self):
        self.assertEqual(ap.unit_upgrade_pairs({1: "x", "y": 2}), [])


class TestCountAppearances(unittest.TestCase):
    """核心计数（游戏 `_find_unit_appearances` 的语义）。"""

    def test_counts_once_per_scenario(self):
        """每个未来场景里出现一次 ⇒ 计 1。"""
        scenario_units = {"s1": {1, 2}, "s2": {2}}
        got = ap.count_appearances(scenario_units, player_ids={1, 2})
        self.assertEqual(got, {1: 1, 2: 2})

    def test_excludes_non_player_units(self):
        scenario_units = {"s1": {1, 99}}
        got = ap.count_appearances(scenario_units, player_ids={1})
        self.assertEqual(got, {1: 1})

    def test_upgrade_propagation_adds_from_to_successor(self):
        """`from` 的出场数**顺延给 `to`**（游戏 `d[from] += copy_d[to]`）。

        ⚠️ 方向由**游戏自己的字节码**定：
        `campaign.pyc:744` 是 `d[unit_id] += copy_d.get(u_id, 0)`，
        而 `unit_id` 是 `add_to_unit` 的键（= `from`）、
        `u_id` 是它的值（= `to`）。
        实测（blitzkrieg 存档 `Blitzkrieg-historical-Conference3.usg`）：
        `d[from] += copy_d[to]` ⇒ 221/221 全对；
        反方向只有 217/221。
        """
        scenario_units = {"s1": {20}}
        got = ap.count_appearances(scenario_units, player_ids={10, 20},
                                   upgrade_pairs=[(10, 20)])
        # 20 自己出现 1 次；10 没出现但**继承** 20 的 1 次
        self.assertEqual(got.get(20), 1)
        self.assertEqual(got.get(10), 1)

    def test_upgrade_propagation_is_one_shot(self):
        """传播用的是**传播前**的副本 ⇒ 不会级联放大。"""
        scenario_units = {"s1": {20, 30}}
        got = ap.count_appearances(scenario_units, player_ids={10, 20, 30},
                                   upgrade_pairs=[(10, 20), (10, 30)])
        # 10 继承 20 与 30 的出场数，但**不**再继承它们继承来的
        self.assertEqual(got.get(10), 2)
        self.assertEqual(got.get(20), 1)
        self.assertEqual(got.get(30), 1)

    def test_upgrade_pairs_are_deduplicated(self):
        """同一个 `(from, to)` 在多个段里出现时**只算一次**。

        ⚠️ 游戏用 `add_to_unit[from].add(to)` ⇒ **set** ⇒ 天然去重。
        实测（blitzkrieg 存档 `Blitzkrieg-Conference2.usg`）：
        不去重会多算（234/238），去重后全对。
        """
        got = ap.count_appearances({"s1": {20}}, player_ids={10, 20},
                                   upgrade_pairs=[(10, 20), (10, 20)])
        self.assertEqual(got.get(10), 1)

    def test_empty_input(self):
        self.assertEqual(ap.count_appearances({}, player_ids={1}), {})


class TestScenarioSet(unittest.TestCase):
    """未来场景集合：链上的段 → 场景，按顺序去重。"""

    def test_collects_and_dedupes(self):
        segments = {
            "s_01": [["a"], ["b"]],
            "s_02": [["b"], ["c"]],
        }
        got = ap.scenarios_from_segments(segments, ["s_01", "s_02"])
        self.assertEqual(got, ["a", "b", "c"])

    def test_skips_missing_segments(self):
        got = ap.scenarios_from_segments({}, ["s_01"])
        self.assertEqual(got, [])

    def test_empty_situation_list(self):
        got = ap.scenarios_from_segments({"s_01": [[], []]}, ["s_01"])
        self.assertEqual(got, [])


class TestPlayerFaction(unittest.TestCase):
    """玩家阵营：从存档读，**不猜**。"""

    def test_read_from_document_main(self):
        self.assertEqual(ap.player_faction_of({"player_faction": "axis"}), "axis")

    def test_missing_returns_none(self):
        self.assertIsNone(ap.player_faction_of({}))

    def test_none_returns_none(self):
        self.assertIsNone(ap.player_faction_of({"player_faction": None}))

    def test_axis_is_a_valid_faction(self):
        """⚠️ 实测存档里 barbarossa/stalingrad/blitzkrieg 的玩家是 **axis**
        ⇒ 「玩家阵营 = allies」这种硬编码是**错的**。"""
        self.assertEqual(ap.player_faction_of({"player_faction": "axis"}), "axis")


class TestUnitFaction(unittest.TestCase):
    """单位阵营：从 `entity_types/unit_types/<type>.yml` 的 `faction` 读。"""

    def test_lookup(self):
        table = {"us_inf_42": "allies", "ger_inf_42": "axis"}
        self.assertEqual(ap.faction_of_unit_type("us_inf_42", table), "allies")

    def test_unknown_type(self):
        self.assertIsNone(ap.faction_of_unit_type("no_such_type", {}))


class TestPublicSurface(unittest.TestCase):
    """模块的公开面（核心库 API 冻结表要同步）。"""

    def test_has_expected_names(self):
        for name in ("segment_chain", "roster_unit_ids", "unit_upgrade_pairs",
                     "count_appearances", "scenarios_from_segments",
                     "player_faction_of", "faction_of_unit_type",
                     "AppearanceReport", "future_appearances"):
            self.assertTrue(hasattr(ap, name), name)

    def test_report_attributes(self):
        r = ap.AppearanceReport(campaign_id="west", player_faction="allies",
                                 current_scenario="overlord",
                                 counts={1: 3}, scenarios=["a", "b"])
        for attr in ("campaign_id", "player_faction", "current_scenario",
                     "counts", "scenarios"):
            self.assertTrue(hasattr(r, attr), attr)

    def test_report_count_of(self):
        r = ap.AppearanceReport(campaign_id="west", player_faction="allies",
                                 current_scenario=None, counts={1: 3},
                                 scenarios=[])
        self.assertEqual(r.count_of(1), 3)
        self.assertEqual(r.count_of(99), 0)


if __name__ == "__main__":
    unittest.main()
