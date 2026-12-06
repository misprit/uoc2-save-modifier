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


class TestChainUpgradePairs(unittest.TestCase):
    """升级对 = **路线上各段自己**的 int→int 对（游戏真值口径）。

    依据 `Campaign._find_unit_appearances`（`campaign.py:736-739`）：
      * 只遍历 `front.get_front_future_segments(front_data)`（**不含当前段**）
        里**每一段自己**的 `get_unit_upgrades()`；
      * `add_to_unit[from].add(to)` 是 **set** ⇒ 同一个 `(from, to)` 在多个段
        出现只算一次；
      * 但**同一个 `from` 映射到多个不同 `to`** 时，每个 `to` 都要算。

    ⚠️ 2026-12-06 实测：旧实现取**整条战线所有段**的升级对（且用
    `setdefault` 只留第一个 `to`），在 blitzkrieg 存档上与游戏差 4 个单位。
    """

    def test_only_segments_on_the_chain_count(self):
        seg_types = {"s_past": {41: 281}, "s_future": {42: 282}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_future"]),
                         [(42, 282)])

    def test_same_from_different_to_are_all_kept(self):
        """fox 战役真实数据：323→107（s_41_08_africa_B）与 323→33（s_42_07_africa）。"""
        seg_types = {"s_a": {323: 107}, "s_b": {323: 33}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_a", "s_b"]),
                         [(323, 107), (323, 33)])

    def test_same_pair_in_two_segments_is_deduped(self):
        seg_types = {"s_a": {41: 281}, "s_b": {41: 281}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_a", "s_b"]),
                         [(41, 281)])

    def test_non_int_pairs_are_ignored(self):
        seg_types = {"s_a": {"ger_inf_39": "ger_inf_40", 98: "nz_arm_43"}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_a"]), [])

    def test_missing_segment_is_skipped(self):
        seg_types = {"s_a": {41: 281}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_a", "s_gone"]),
                         [(41, 281)])

    def test_order_follows_the_chain(self):
        seg_types = {"s_a": {2: 20}, "s_b": {1: 10}}
        self.assertEqual(ap.chain_upgrade_pairs(seg_types, ["s_b", "s_a"]),
                         [(1, 10), (2, 20)])

    def test_empty_chain(self):
        self.assertEqual(ap.chain_upgrade_pairs({"s_a": {1: 2}}, []), [])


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


class TestBranchSegments(unittest.TestCase):
    """分支段（`alternatives`）的收集。"""

    def test_collects_alternative_segments(self):
        tracks = {
            "c_01": {"start": {"default_segment": "s_01", "alternatives": []}},
            "c_02": {"s_01": {"default_segment": "s_02",
                              "alternatives": [{"segment": "s_02_alt"}]}},
        }
        self.assertEqual(ap.branch_segments(tracks), ["s_02_alt"])

    def test_dedupes(self):
        tracks = {
            "c_01": {"a": {"default_segment": "x",
                           "alternatives": [{"segment": "alt"}]}},
            "c_02": {"b": {"default_segment": "y",
                           "alternatives": [{"segment": "alt"}]}},
        }
        self.assertEqual(ap.branch_segments(tracks), ["alt"])

    def test_no_alternatives(self):
        tracks = {"c_01": {"a": {"default_segment": "x", "alternatives": []}}}
        self.assertEqual(ap.branch_segments(tracks), [])

    def test_empty(self):
        self.assertEqual(ap.branch_segments({}), [])


class TestRosterSourcePreference(unittest.TestCase):
    """名册数据源：**优先存档，回落游戏包**。

    ⚠️ 2026-12-06 实测：本机 `_packages/.../west.usc` 的内容被**删空**
       ⇒ 只读游戏包会算出 **0** 个单位。
       （原因：**本会话自己的探针**构造 `SerializationDirectory` 没传 `mode='r'`，
       默认 `'w'` ⇒ 永久删除目录；已由用户用 Steam 恢复 ⇒ 见研究文档 §34。）
    ⇒ 存档的 `document/scenarios/<场景>/` 才是**可靠来源**
    （实测它与游戏包**逐字节相同**，且就是玩家存档里的实际配置）。

    判据：存档里有 ⇒ 用存档的；存档里没有 ⇒ 用游戏包的。
    """

    def test_save_roster_wins_over_package(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            pkg = tmp / "pkg"
            (pkg / "scenarios" / "s1").mkdir(parents=True)
            import yaml
            (pkg / "scenarios" / "s1" / "units.yml").write_text(
                yaml.safe_dump([{"id": 999}]), encoding="utf-8")

            class FakeSave:
                def __init__(self, roster):
                    self._roster = roster

                def read_yaml(self, name, default=None):
                    if name == "document/scenarios/s1/units.yml":
                        return self._roster
                    return default

            got = ap.scenario_roster_ids(
                FakeSave([{"id": 1}, {"id": 2}]), pkg, "s1")
            self.assertEqual(got, {1, 2})

    def test_falls_back_to_package(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            pkg = tmp / "pkg"
            (pkg / "scenarios" / "s1").mkdir(parents=True)
            import yaml
            (pkg / "scenarios" / "s1" / "units.yml").write_text(
                yaml.safe_dump([{"id": 999}]), encoding="utf-8")

            class FakeSave:
                def read_yaml(self, name, default=None):
                    return default

            got = ap.scenario_roster_ids(FakeSave(), pkg, "s1")
            self.assertEqual(got, {999})


class TestVariantRoster(unittest.TestCase):
    """变体名册 = **基础 − 被删 + 变体新增**（游戏的补计机制）。

    ⚠️ **用户提醒过**：「变体名册单位不应该下降很多…… 不能只看变体的
       文件夹里有的文件」——
       变体目录里**只有该变体特有的单位**，其余要从**基础**补进来。
       实测 west 的 `bocage`：基础 63 条 ⇒ 变体 10~25 条；
       只看变体文件夹 ⇒ 我方单位数从 32 掉到 9~15（**错的**）。

    机制来源：游戏 `variant_serialization.pyc:44-56` 的字节码。
    """

    def _dirs(self, tmp, base_units, var_units, deleted):
        import yaml
        base = tmp / "base"
        var = tmp / "var"
        base.mkdir()
        var.mkdir()
        (base / "units.yml").write_text(
            yaml.safe_dump(base_units, allow_unicode=True), encoding="utf-8")
        (var / "units.yml").write_text(
            yaml.safe_dump(var_units, allow_unicode=True), encoding="utf-8")
        if deleted is not None:
            (var / "deleted_entities.yml").write_text(
                yaml.safe_dump(deleted, allow_unicode=True), encoding="utf-8")
        return base, var

    def test_base_units_are_merged_in(self):
        """变体只有 2 个单位，但基础有 5 个 ⇒ 结果应有 5 个。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            base, var = self._dirs(
                tmp,
                [{"id": i} for i in range(1, 6)],
                [{"id": 1}, {"id": 2}],
                None)
            got = ap.variant_roster_ids(base, var, None)
            self.assertEqual(got, {1, 2, 3, 4, 5})

    def test_deleted_units_are_removed(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            base, var = self._dirs(
                tmp,
                [{"id": i} for i in range(1, 6)],
                [{"id": 1}, {"id": 2}],
                {"units": [3, 4]})
            got = ap.variant_roster_ids(base, var, {"units": [3, 4]})
            self.assertEqual(got, {1, 2, 5})

    def test_variant_only_units_are_added(self):
        """变体**新增**的基础没有的单位 ⇒ 保留。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            base, var = self._dirs(
                tmp,
                [{"id": 1}],
                [{"id": 1}, {"id": 99}],
                None)
            got = ap.variant_roster_ids(base, var, None)
            self.assertEqual(got, {1, 99})

    def test_missing_variant_file_falls_back_to_base(self):
        """变体目录没有 `units.yml` ⇒ 全部用基础。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            base = tmp / "base"
            var = tmp / "var"
            base.mkdir()
            var.mkdir()
            import yaml
            (base / "units.yml").write_text(
                yaml.safe_dump([{"id": 1}, {"id": 2}]), encoding="utf-8")
            got = ap.variant_roster_ids(base, var, None)
            self.assertEqual(got, {1, 2})


class TestVariantRosterThreeFiles(unittest.TestCase):
    """变体名册 = **三文件**（`units` / `enroute_units` / `prepositioned_assets`）。

    规则来源：游戏 `variant_serialization.pyc` 的字节码 + 与游戏真值对拍
    （`docs/证据脚本/e176_variant_three_files.py`：**108/108** 一致；
    只看 `units.yml` 的旧口径在 **90/108** 个变体上是错的）。

    * `units.yml` / `prepositioned_assets.yml` 在 `_entity_filenames` 里
      ⇒ **变体条目原样保留** + 基础里 id 不在（`deleted_entities` ∪ 变体 id）的补进来；
      `deleted_entities` 的键分别是 **`units`** 与 **`pp_assets`**；
    * `enroute_units.yml` **不在** `_entity_filenames` 里
      ⇒ **只看变体目录**，基础的在途单位**不继承**（变体没这文件 ⇒ 一个都没有）。
    """

    @staticmethod
    def _write(d, name, data):
        import yaml
        (d / name).write_text(yaml.safe_dump(data, allow_unicode=True),
                              encoding="utf-8")

    def _mk(self, tmp, base_files, var_files):
        base = tmp / "base"
        var = tmp / "var"
        base.mkdir()
        var.mkdir()
        for n, v in base_files.items():
            self._write(base, n, v)
        for n, v in var_files.items():
            self._write(var, n, v)
        return base, var

    # ---- 游戏包目录版 ----

    def test_enroute_base_is_not_inherited(self):
        """变体目录没有 `enroute_units.yml` ⇒ 基础的在途单位**不继承**。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [{"id": 1}],
                 "enroute_units.yml": [{"unit": {"id": 10}}]},
                {"units.yml": [{"id": 1}]})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {1})

    def test_enroute_variant_file_replaces_base(self):
        """变体有自己的 `enroute_units.yml` ⇒ 只用变体那份。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [{"id": 1}],
                 "enroute_units.yml": [{"unit": {"id": 10}}]},
                {"units.yml": [{"id": 1}],
                 "enroute_units.yml": [{"unit": {"id": 20}}]})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {1, 20})

    def test_pp_assets_merged_with_pp_assets_key(self):
        """预置资产按**条目自己的 id** 合并，删除键是 `pp_assets`。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [],
                 "prepositioned_assets.yml": [
                     {"id": 1, "unit": {"id": 100}},
                     {"id": 2, "unit": {"id": 101}}]},
                {"prepositioned_assets.yml": [{"id": 1, "unit": {"id": 200}}],
                 "deleted_entities.yml": {"pp_assets": [2]}})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {200})

    def test_pp_assets_base_is_merged_in(self):
        """变体没动到的预置资产 ⇒ 从基础补进来。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [],
                 "prepositioned_assets.yml": [
                     {"id": 1, "unit": {"id": 100}},
                     {"id": 2, "unit": {"id": 101}}]},
                {"prepositioned_assets.yml": [{"id": 1, "unit": {"id": 200}}]})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {200, 101})

    def test_deleted_does_not_drop_variant_own_entry(self):
        """`deleted_entities` 只挡**基础**条目；变体自己的条目原样保留。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [{"id": 3}, {"id": 4}]},
                {"units.yml": [{"id": 3}],
                 "deleted_entities.yml": {"units": [3]}})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {3, 4})

    def test_units_merge_plus_enroute_and_pp(self):
        """三文件一起：units 合并 + 变体在途 + 预置资产合并。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [{"id": 1}, {"id": 2}, {"id": 3}],
                 "enroute_units.yml": [{"unit": {"id": 10}}],
                 "prepositioned_assets.yml": [{"id": 1, "unit": {"id": 100}}]},
                {"units.yml": [{"id": 1}, {"id": 99}],
                 "enroute_units.yml": [{"unit": {"id": 20}}],
                 "prepositioned_assets.yml": [{"id": 2, "unit": {"id": 200}}],
                 "deleted_entities.yml": {"units": [3]}})
            got = ap.variant_roster_unit_ids(base, var)
            self.assertEqual(got, {1, 2, 99, 20, 100, 200})

    def test_deleted_entities_argument_is_used(self):
        """显式传入的 `deleted_entities` 优先于变体目录里的文件。"""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            base, var = self._mk(
                Path(d),
                {"units.yml": [{"id": 1}, {"id": 2}]},
                {"units.yml": [{"id": 1}]})
            got = ap.variant_roster_unit_ids(base, var, {"units": [2]})
            self.assertEqual(got, {1})

    # ---- 存档版（`document/scenarios/<场景>/variants/<变体>/`）----

    class _FakeSave:
        def __init__(self, files):
            self._files = files

        def read_yaml(self, name):
            if name not in self._files:
                raise KeyError(name)
            return self._files[name]

    def test_from_save_reads_three_files(self):
        save = self._FakeSave({
            "document/scenarios/bocage/units.yml": [{"id": 1}, {"id": 2}],
            "document/scenarios/bocage/enroute_units.yml":
                [{"unit": {"id": 10}}],
            "document/scenarios/bocage/prepositioned_assets.yml":
                [{"id": 1, "unit": {"id": 100}}],
            "document/scenarios/bocage/variants/caen/units.yml":
                [{"id": 1}, {"id": 99}],
            "document/scenarios/bocage/variants/caen/enroute_units.yml":
                [{"unit": {"id": 20}}],
            "document/scenarios/bocage/variants/caen/"
            "prepositioned_assets.yml": [{"id": 2, "unit": {"id": 200}}],
            "document/scenarios/bocage/variants/caen/deleted_entities.yml":
                {"units": [2]},
        })
        got = ap.variant_roster_ids_from_save(save, "bocage", "caen")
        self.assertEqual(got, {1, 99, 20, 100, 200})

    def test_from_save_enroute_base_not_inherited(self):
        save = self._FakeSave({
            "document/scenarios/bocage/units.yml": [{"id": 1}],
            "document/scenarios/bocage/enroute_units.yml":
                [{"unit": {"id": 10}}],
            "document/scenarios/bocage/variants/caen/units.yml": [{"id": 1}],
        })
        got = ap.variant_roster_ids_from_save(save, "bocage", "caen")
        self.assertEqual(got, {1})

    def test_from_save_returns_empty_when_nothing_present(self):
        save = self._FakeSave({})
        self.assertEqual(
            ap.variant_roster_ids_from_save(save, "bocage", "caen"), set())


class TestVariantSelection(unittest.TestCase):
    """变体判定（游戏 `_Segment.variant_to_play` 的口径）。

    ⚠️ 规则是**反汇编 + settrace 实测**定出来的，不是猜的：
      * 候选规则 `tokens` = 「来源场景 → token 列表」；
      * `fetched[k]` = 玩家在来源场景 k 下**全部**的 token
        ∩ 该场景的**可用 token 集**（`_used_scenario_tokens[(场景, k)]`）
        —— ⚠️ **不按候选规则过滤 token**；
      * 命中条件：`候选规则 tokens == fetched`（**首个命中即返回**）；
      * 全不命中 ⇒ `None`（游戏退回该场景的默认变体）。
    实测：5 个战役 / 32 个存档 × 2 套输入 ⇒ **468/468 与游戏一致**。
    """

    def test_matches_when_player_has_exactly_the_rule_tokens(self):
        needed = {("bocage", "caen"): {"overlord": ["caen"]}}
        used = {("bocage", "overlord"): {"caen", "pegasus", "st_lo"}}
        got = ap.select_variant(needed, used, "bocage",
                                [("overlord", "caen")])
        self.assertEqual(got, "caen")

    def test_no_match_returns_none(self):
        needed = {("bocage", "caen"): {"overlord": ["caen"]}}
        used = {("bocage", "overlord"): {"caen", "pegasus", "st_lo"}}
        # 玩家没有 overlord 场景的 token ⇒ fetched 为空 ⇒ 不匹配
        self.assertIsNone(ap.select_variant(needed, used, "bocage", []))

    def test_picks_the_rule_equal_to_player_tokens(self):
        """玩家 token 全部命中时，命中**唯一**那条规则。"""
        needed = {
            ("bocage", "caen"): {"overlord": ["caen"]},
            ("bocage", "caen_peg"): {"overlord": ["caen", "pegasus"]},
            ("bocage", "st_lo_peg_caen"): {"overlord": ["caen", "pegasus",
                                                       "st_lo"]},
        }
        used = {("bocage", "overlord"): {"caen", "pegasus", "st_lo"}}
        got = ap.select_variant(needed, used, "bocage",
                                [("overlord", "caen"), ("overlord", "pegasus"),
                                 ("overlord", "st_lo")])
        self.assertEqual(got, "st_lo_peg_caen")

    def test_other_scenario_rules_are_ignored(self):
        """别的场景的规则不参与。"""
        needed = {
            ("bocage", "caen"): {"overlord": ["caen"]},
            ("normandy_breakout", "breakout"): {"bocage": ["breakout"]},
        }
        used = {("bocage", "overlord"): {"caen"}}
        got = ap.select_variant(needed, used, "bocage",
                                [("overlord", "caen")])
        self.assertEqual(got, "caen")

    def test_token_outside_used_set_is_excluded(self):
        """玩家有但**该场景用不到**的 token 不计入 fetched。"""
        needed = {("bocage", "caen"): {"overlord": ["caen"]}}
        used = {("bocage", "overlord"): {"caen"}}
        # 玩家还有 st_lo，但该场景的可用集里没有 ⇒ fetched 只有 caen
        got = ap.select_variant(needed, used, "bocage",
                                [("overlord", "caen"), ("overlord", "st_lo")])
        self.assertEqual(got, "caen")


class TestPublicSurface(unittest.TestCase):
    """模块的公开面（核心库 API 冻结表要同步）。"""

    def test_has_expected_names(self):
        for name in ("segment_chain", "roster_unit_ids", "unit_upgrade_pairs",
                     "count_appearances", "scenarios_from_segments",
                     "player_faction_of", "faction_of_unit_type",
                     "tokens_list_2_dict", "select_variant", "branch_segments",
                     "variant_roster_ids", "variant_roster_unit_ids",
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
