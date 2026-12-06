"""路线路图的**显示名**（段名 / 单位名）—— 核心库只读层。

背景（用户 2026-12-06 要求）：路线路图上原本显示的是**游戏底层键名**
（段 id `s_44_10_france_1`、单位只显示「单位 297」）⇒ 要换成**游戏内显示名**。

口径：
  * 名字**绝不自己翻译**（规范 §5.7）—— 只取游戏自带 locale 的键
    （段 `data.yml` 的 `name_brief`、单位条目的 `name_brief`）；
  * **存档优先**：存档的 `document/` 才是玩家实际在用的战役文档
    （与 `_save_front_segments` 同理），游戏包只作回落；
  * 单位名三层（先到先得）：存档根 `units.yml`（玩家当前单位，可能被改过名）
    → 存档 `document/units.yml`（战役文档的全部单位）
    → 存档 `document/scenarios/*` 名册 → 游戏包 `scenarios/*` 名册。

本文件测**纯逻辑**（合成夹具，任何机器都能跑）＋ 一组**真实存档**的双语护栏
（没有存档 / 没有游戏 ⇒ 跳过，不是失败）。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from save_modifier_core import appearances as ap  # noqa: E402


class FakeSave:
    """只读存档替身：`list_names()` / `read_yaml(name)` / `root_units()`。"""

    def __init__(self, entries=None, root_units=None):
        self._e = dict(entries or {})
        self._ru = list(root_units or [])

    def list_names(self):
        return list(self._e)

    def read_yaml(self, name, default=None):
        return self._e.get(name, default)

    def root_units(self):
        return self._ru


def _write_yaml(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        yaml.safe_dump(data, f, allow_unicode=True)


class TestSegmentNameKeys(unittest.TestCase):
    """段名键：存档优先、游戏包回落。"""

    def _pkg(self, root: Path):
        _write_yaml(root / "fronts" / "france" / "segments" / "s_a" / "data.yml",
                    {"name_brief": "id_plan_pkg_a", "situations": [["sc1"]]})
        _write_yaml(root / "fronts" / "france" / "segments" / "s_b" / "data.yml",
                    {"name_brief": "id_plan_pkg_b", "situations": []})
        _write_yaml(root / "fronts" / "france" / "segments" / "s_c" / "data.yml",
                    {"situations": []})          # 没名字键
        return root

    def test_save_overrides_package(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._pkg(Path(td))
            save = FakeSave({
                "document/fronts/france/segments/s_a/data.yml":
                    {"name_brief": "id_plan_save_a", "situations": [["sc1"]]},
            })
            got = ap.segment_name_keys(save, root, "france")
            self.assertEqual(got.get("s_a"), "id_plan_save_a",
                             "存档那份才是玩家在用的战役文档")
            self.assertEqual(got.get("s_b"), "id_plan_pkg_b",
                             "存档里没有的段用游戏包")

    def test_segment_without_name_key_is_absent(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._pkg(Path(td))
            got = ap.segment_name_keys(FakeSave(), root, "france")
            self.assertNotIn("s_c", got, "没有 name_brief 的段不该凭空造一个键")

    def test_unknown_front_and_empty_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(ap.segment_name_keys(FakeSave(), Path(td), "italy"), {})
            self.assertEqual(ap.segment_name_keys(FakeSave(), None, "france"), {})

    def test_broken_save_entry_does_not_kill_the_rest(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._pkg(Path(td))

            class Boom(FakeSave):
                def read_yaml(self, name, default=None):
                    if "s_a" in name:
                        raise ValueError("坏条目")
                    return super().read_yaml(name, default)

            save = Boom({"document/fronts/france/segments/s_a/data.yml": {}})
            got = ap.segment_name_keys(save, root, "france")
            self.assertEqual(got.get("s_b"), "id_plan_pkg_b")


class TestSaveUnitNameKeys(unittest.TestCase):
    """存档里的「单位 id → name_brief」：根单位 → document/units.yml → 场景名册。"""

    def test_root_units_win_over_document(self):
        save = FakeSave(
            entries={"document/units.yml": [
                {"id": 7, "name_brief": "id_unit_doc_7"},
                {"id": 8, "name_brief": "id_unit_doc_8"},
            ]},
            root_units=[{"id": 7, "name_brief": "玩家改过的名字"}])
        got = ap.save_unit_name_keys(save)
        self.assertEqual(got[7], "玩家改过的名字",
                         "根 units.yml 是玩家当前单位（可能被改过名）")
        self.assertEqual(got[8], "id_unit_doc_8")

    def test_document_units_cover_units_not_in_root(self):
        """后续登场的单位此刻不在存档根 `units.yml` 里 ⇒ 靠战役文档。"""
        save = FakeSave(entries={"document/units.yml": [
            {"id": 297, "name_brief": "id_unit_name_brief_1_dot__ATF"}]})
        self.assertEqual(ap.save_unit_name_keys(save),
                         {297: "id_unit_name_brief_1_dot__ATF"})

    def test_scenario_roster_is_the_last_save_layer(self):
        save = FakeSave(entries={
            "document/scenarios/sc1/units.yml": [
                {"id": 11, "name_brief": "id_unit_sc_11"}],
            "document/scenarios/sc1/enroute_units.yml": [
                {"unit": {"id": 12, "name_brief": "id_unit_sc_12"}},
                {"unit": {"id": 13}},                       # 没名字键
            ],
            "document/scenarios/sc1/prepositioned_assets.yml": [
                {"unit": {"id": 14, "name_brief": "id_unit_sc_14"}}],
        })
        got = ap.save_unit_name_keys(save)
        self.assertEqual(got.get(11), "id_unit_sc_11")
        self.assertEqual(got.get(12), "id_unit_sc_12")
        self.assertEqual(got.get(14), "id_unit_sc_14")
        self.assertNotIn(13, got)

    def test_bad_entries_are_skipped(self):
        save = FakeSave(entries={"document/units.yml": [
            "不是字典", {"name_brief": "没 id"}, {"id": "abc", "name_brief": "x"},
            {"id": 21, "name_brief": ""}, {"id": 22, "name_brief": "id_ok"}]})
        self.assertEqual(ap.save_unit_name_keys(save), {22: "id_ok"})

    def test_save_without_helpers_returns_empty(self):
        self.assertEqual(ap.save_unit_name_keys(object()), {})


class TestCampaignUnitNameKeys(unittest.TestCase):
    """游戏包里的「单位 id → name_brief」（场景名册）。"""

    def test_first_name_wins_and_all_three_files_count(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_yaml(root / "scenarios" / "sc1" / "units.yml", [
                {"id": 1, "name_brief": "id_first"},
                {"id": 2, "name_brief": "id_two"},
            ])
            _write_yaml(root / "scenarios" / "sc2" / "units.yml", [
                {"id": 1, "name_brief": "id_second"},
            ])
            _write_yaml(root / "scenarios" / "sc2" / "enroute_units.yml", [
                {"unit": {"id": 3, "name_brief": "id_three"}}])
            got = ap.campaign_unit_name_keys(root)
            self.assertEqual(got[1], "id_first")
            self.assertEqual(got[2], "id_two")
            self.assertEqual(got[3], "id_three")

    def test_missing_dir_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(ap.campaign_unit_name_keys(Path(td) / "nope"), {})
        self.assertEqual(ap.campaign_unit_name_keys(None), {})


class TestRealSaveNames(unittest.TestCase):
    """真实存档护栏：名字键在**中英两种语言**里都取得到（不自己翻译）。"""

    @classmethod
    def setUpClass(cls):
        from tests._helpers import find_saves
        cands = [p for p in find_saves(limit_per_dir=50)
                 if "west" in p.name.lower()]
        if not cands:
            raise unittest.SkipTest("本机没有 west 战役存档")
        from save_modifier_core import open_save
        from save_modifier_core.paths import CorePaths
        cls.paths = CorePaths.discover()
        cls.save_path = cands[0]
        cls.save = open_save(str(cls.save_path))
        cls.cid = str((cls.save.root_main() or {}).get("campaign_id") or "")
        cls.cdir = ap._find_campaign_dir(cls.paths, cls.cid)
        if not cls.cid or cls.cdir is None:
            raise unittest.SkipTest("这个存档没有战役目录")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.save.close()
        except Exception:
            pass

    def _stores(self):
        from save_modifier_core.locale import TranslationStore
        return (TranslationStore(self.paths, locale="chi"),
                TranslationStore(self.paths, locale="eng"))

    def test_every_segment_name_resolves_in_both_languages(self):
        chi, eng = self._stores()
        seen = 0
        for front in ("france", "italy"):
            for seg, key in ap.segment_name_keys(self.save, self.cdir,
                                                 front).items():
                seen += 1
                self.assertTrue(chi.get(key, ""),
                                "段 %s 的名字键 %s 中文取不到" % (seg, key))
                self.assertTrue(eng.get(key, ""),
                                "段 %s 的名字键 %s 英文取不到" % (seg, key))
        self.assertTrue(seen, "一条段名都没取到（口径错了？）")

    def test_counts_units_are_named_in_both_languages(self):
        """后续登场的每个单位：能取到名字的，中英都必须取得到。"""
        chi, eng = self._stores()
        rep = ap.future_appearances(self.save)
        ids = sorted(int(k) for k in (rep.counts or {}))
        self.assertTrue(ids, "这个存档算不出后续登场单位")
        keys = ap.save_unit_name_keys(self.save)
        missing = [i for i in ids if i not in keys]
        if missing:
            pkg = ap.campaign_unit_name_keys(self.cdir)
            keys = dict(pkg, **keys)
            missing = [i for i in ids if i not in keys]
        named = [i for i in ids if i in keys]
        self.assertTrue(named, "一个带名字的单位都没有（口径错了？）")
        for uid in named:
            key = keys[uid]
            if not key.startswith("id_"):
                continue                      # 明文名（玩家改过 / 游戏直接给明文）
            self.assertTrue(chi.get(key, ""),
                            "单位 %d 的名字键 %s 中文取不到" % (uid, key))
            self.assertTrue(eng.get(key, ""),
                            "单位 %d 的名字键 %s 英文取不到" % (uid, key))
        # 完全没名字的 id 允许存在（界面回落「单位 {id}」），但不能是大多数
        self.assertLess(len(missing), len(ids) / 2,
                        "大半单位没名字：%s" % missing[:20])


if __name__ == "__main__":
    unittest.main()
