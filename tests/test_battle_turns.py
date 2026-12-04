# -*- coding: utf-8 -*-
"""护栏：战斗回合的**两块独立编辑**（用户 2026-12-04 拍板）。

**为什么是两块**（研究见 `docs/回合数修改-可行性研究.md`）

* `base_num_turns`（战斗总闸）与各目标的 `model.turns`（期限）在游戏里
  **各判各的**（`EndTurn` 看 `turn == num_turns`；目标判定看
  `game.turn > self.turns`）⇒ 两者可以**分别改**，不该绑死；
* 实际结算上限 = `base_num_turns` + **难度加成**（`Game.num_turns` 是
  @property，每次结算都重算；加成表 `extra_turns_on_scenario_length`
  只有 easy/normal，hard/classic = 0）⇒ 校验「目标期限 ≤ 总回合」必须按
  **实际上限**算，否则 easy 存档里合法的期限（实测 10 > base 8）会被误拒；
* 目标期限的**下界是当前回合**：游戏判定 `game.turn > self.turns` ⇒ 超期，
  另有 `turn == turns and phase > 0` ⇒ 非主目标直接判失败
  ⇒ 改到 ≤ 当前回合 = 读档即失败，必须拒绝；
* `model.hold`（坚守回合）**不动**（用户拍板）；
* 改总回合必须**同步 archive 内层快照** —— 游戏内撤销会用快照覆盖它；
  改目标期限**不必**（撤销覆盖的是目标的实体状态，期限不在实例上）；
* 终态目标（`state` = 2 / 4）改期限**救不回来** ⇒ 拒绝并点名；
* `turn`（当前回合）是 archive 索引键 ⇒ **绝不提供写入**。
"""

import io
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
REPO_SRC = REPO / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

from save_modifier_core import Edit, open_save  # noqa: E402
from save_modifier_core.packing import verify  # noqa: E402

from ._fixtures import dump, make_save  # noqa: E402

STAMP = (2026, 1, 2, 3, 4, 6)


def _inner(snapshots: dict[str, dict[str, bytes]]) -> bytes:
    """造一个像游戏 archive 的内层 ZIP。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for snap, files in snapshots.items():
            for name, data in files.items():
                zi = zipfile.ZipInfo("%s/%s" % (snap, name), date_time=STAMP)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o600 << 16
                zi.create_system = 0
                z.writestr(zi, data)
    return buf.getvalue()


def _snapshot_main(base: int, turn: int) -> bytes:
    return dump({"ar_ord": 10, "base_num_turns": base, "phase": 0,
                 "turn": turn, "turn_len": 3})


def _default_objectives() -> list:
    return [
        {"id": 1, "faction": "axis", "player_faction": "allies",
         "primary": True, "state": 0, "end_turn_state": 0,
         "earned": None, "turn_captured": None,
         "name_brief": "id_obj_1",
         "model": {"type": "take_hold", "turns": 2, "hold": -1,
                   "uv": [10, 20]}},
        {"id": 2, "faction": "axis", "player_faction": "allies",
         "primary": False, "state": 0, "end_turn_state": 0,
         "earned": None, "turn_captured": None,
         "name_brief": "id_obj_2",
         "model": {"type": "take_hold", "turns": 5, "hold": 3,
                   "uv": [11, 21]}},
        {"id": 3, "faction": "axis", "player_faction": "allies",
         "primary": False, "state": 0, "end_turn_state": 0,
         "earned": None, "turn_captured": None,
         "name_brief": "id_obj_3",
         "model": {"type": "prisoners", "num": 20, "_count": 0}},
    ]


def make_battle_save(path: Path, *, base: int = 8, turn: int = 1,
                     level: str = "hard",
                     objectives: list | None = None,
                     archive: bytes | None = None) -> Path:
    """在 `make_save` 的基础上补齐「战斗进行中」需要的回合相关条目。"""
    if objectives is None:
        objectives = _default_objectives()
    if archive is None:
        archive = _inner({
            "turn_01_phase_00_allies": {
                "main.yml": _snapshot_main(base, 1),
                "ar_list.yml": dump([{"ar_ord": 0, "ar_type": "start_turn"}]),
                "fow.npz": b"\x93NUMPY\x00fake-fow",
            },
            "turn_01_phase_01_axis": {
                "main.yml": _snapshot_main(base, 1),
                "ar_list.yml": dump([{"ar_ord": 1, "ar_type": "end_turn"}]),
                "own.npz": b"\x93NUMPY\x00fake-own",
            },
        })
    return make_save(
        path,
        main_overrides={"level": level},
        battle_overrides={"base_num_turns": base, "turn": turn, "phase": 0,
                          "completed": False, "outcome_status": False},
        extra_entries={
            "games/avalanche/objectives.yml": dump(objectives),
            "games/avalanche/archive": archive,
        })


def _read_inner(path: Path) -> zipfile.ZipFile:
    with zipfile.ZipFile(path) as z:
        raw = z.read("games/avalanche/archive")
    return zipfile.ZipFile(io.BytesIO(raw))


class BattleTotalTurns(unittest.TestCase):
    """① 战斗总回合上限（`battle_total_turns`）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_total_turns_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg")

    def test_writes_main_and_archive_snapshots(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(12)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        import yaml
        with zipfile.ZipFile(self.path) as z:
            main = yaml.safe_load(z.read("games/avalanche/main.yml"))
        self.assertEqual(main["base_num_turns"], 12)
        inner = _read_inner(self.path)
        for name in inner.namelist():
            if name.endswith("/main.yml"):
                d = yaml.safe_load(inner.read(name))
                self.assertEqual(d["base_num_turns"], 12, name)

    def test_only_main_and_archive_change(self):
        original = self.tmp / "orig.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(12)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        rep = verify(original, self.path)
        self.assertEqual({"games/avalanche/main.yml",
                          "games/avalanche/archive"}, set(rep.changed))
        self.assertFalse(rep.reordered)
        self.assertEqual([], rep.added)

    def test_inner_other_entries_byte_identical(self):
        before = _read_inner(self.path)
        before_map = {n: before.read(n) for n in before.namelist()}
        before_order = before.namelist()
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(12)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        after = _read_inner(self.path)
        self.assertEqual(after.namelist(), before_order)
        for n in after.namelist():
            if n.endswith("/main.yml"):
                continue
            self.assertEqual(after.read(n), before_map[n], n)

    def test_below_current_turn_is_refused(self):
        """上限调到当前回合之前 ⇒ 战斗永远不会结算。"""
        p = make_battle_save(self.tmp / "t3.usg", turn=3)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(2)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("当前回合" in e for e in plan.errors), plan.errors)

    def test_equal_to_current_turn_is_allowed(self):
        p = make_battle_save(self.tmp / "t3ok.usg", turn=3)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(3)])
        self.assertTrue(plan.ok, plan.errors)

    def test_non_integer_and_too_small_are_refused(self):
        for bad in ("12", 12.0, True, None, 0, -3):
            with open_save(str(self.path)) as save:
                plan = save.plan_edit([Edit.battle_total_turns(bad)])
            self.assertFalse(plan.ok, "total=%r 应被拒绝" % (bad,))

    def test_warning_when_objective_exceeds_new_limit(self):
        """上限调小后有些目标达不成 ⇒ 给提醒（不阻断）。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_total_turns(3)])
            self.assertTrue(plan.ok, plan.errors)
            self.assertTrue(any("永远达不成" in w for w in plan.warnings),
                            plan.warnings)


class BattleObjectiveTurns(unittest.TestCase):
    """② 某个目标的期限（`battle_objective_turns`）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_obj_turns_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg")

    def _objectives(self, path):
        import yaml
        with zipfile.ZipFile(path) as z:
            return yaml.safe_load(z.read("games/avalanche/objectives.yml"))

    def test_writes_only_turns_hold_untouched(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, 7)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        objs = self._objectives(self.path)
        self.assertEqual(objs[1]["model"]["turns"], 7)
        self.assertEqual(objs[1]["model"]["hold"], 3)      # hold 不动
        self.assertEqual(objs[0]["model"]["turns"], 2)     # 别的目标不动

    def test_archive_is_untouched(self):
        """改目标期限**不必**动 archive（撤销覆盖的是实体状态，不是期限）。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, 7)])
            self.assertTrue(plan.ok, plan.errors)
            self.assertNotIn("games/avalanche/archive", set(plan.changed_entries))

    def test_at_or_below_current_turn_is_refused(self):
        """期限 ≤ 当前回合 ⇒ 读档即判超期失败。"""
        p = make_battle_save(self.tmp / "t5.usg", turn=5)
        for bad in (5, 4, 1):
            with open_save(str(p)) as save:
                plan = save.plan_edit([Edit.battle_objective_turns(2, bad)])
            self.assertFalse(plan.ok, "期限 %d 应被拒绝" % bad)
            self.assertTrue(any("当前回合" in e for e in plan.errors),
                            plan.errors)

    def test_above_current_turn_is_allowed(self):
        p = make_battle_save(self.tmp / "t5ok.usg", turn=5)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, 6)])
        self.assertTrue(plan.ok, plan.errors)

    def test_over_total_limit_is_refused(self):
        """hard（加成 0）⇒ 实际上限 = base = 8。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, 9)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("超过总回合上限" in e for e in plan.errors),
                        plan.errors)

    def test_difficulty_extra_is_counted_in_the_limit(self):
        """easy（加成 5）⇒ 实际上限 = 8 + 5 = 13 ⇒ 期限 9 合法。"""
        with mock.patch("save_modifier_core.handlers.difficulty_extra",
                        return_value=5):
            with open_save(str(self.path)) as save:
                plan = save.plan_edit([Edit.battle_objective_turns(2, 9)])
            self.assertTrue(plan.ok, plan.errors)

    def test_minus_one_means_no_deadline(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, -1)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        objs = self._objectives(self.path)
        self.assertEqual(objs[1]["model"]["turns"], -1)

    def test_zero_and_other_bad_values_are_refused(self):
        for bad in (0, -2, "7", 7.0, None):
            with open_save(str(self.path)) as save:
                plan = save.plan_edit([Edit.battle_objective_turns(2, bad)])
            self.assertFalse(plan.ok, "turns=%r 应被拒绝" % (bad,))

    def test_final_state_objective_is_refused(self):
        for st in (2, 4):
            objectives = [
                {"id": 7, "faction": "axis", "player_faction": "allies",
                 "primary": False, "state": st, "end_turn_state": st,
                 "earned": None, "turn_captured": None, "name_brief": "lost",
                 "model": {"type": "take_hold", "turns": 5, "hold": -1,
                           "uv": [3, 4]}},
            ]
            p = make_battle_save(self.tmp / ("final%d.usg" % st),
                                 objectives=objectives)
            with open_save(str(p)) as save:
                plan = save.plan_edit([Edit.battle_objective_turns(7, 6)])
            self.assertFalse(plan.ok)
            self.assertTrue(any("终态" in e for e in plan.errors), plan.errors)

    def test_unknown_objective_is_refused(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(99, 6)])
        self.assertFalse(plan.ok)

    def test_not_in_battle_is_refused(self):
        p = make_save(self.tmp / "nobattle.usg",
                      main_overrides={"in_state": {"scenario": None}})
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_objective_turns(2, 6)])
        self.assertFalse(plan.ok)


class BatchCrossCheck(unittest.TestCase):
    """③ 同一批里两块一起改 ⇒ 交叉校验按**改完之后**的值。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_batch_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg")

    def test_uses_the_new_total_in_the_same_batch(self):
        """总回合 8 → 20，期限 9：按旧 base（8）会误拒，按新值（20）应通过。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([
                Edit.battle_total_turns(20),
                Edit.battle_objective_turns(2, 9),
            ])
        self.assertTrue(plan.ok, plan.errors)

    def test_rejects_over_the_new_total(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([
                Edit.battle_total_turns(6),
                Edit.battle_objective_turns(2, 7),
            ])
        self.assertFalse(plan.ok)
        self.assertTrue(any("超过总回合上限" in e for e in plan.errors),
                        plan.errors)

    def test_order_does_not_matter(self):
        """目标那条先写、总回合那条后写 ⇒ 结果一样。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([
                Edit.battle_objective_turns(2, 9),
                Edit.battle_total_turns(20),
            ])
        self.assertTrue(plan.ok, plan.errors)


class BattleTurnsInfo(unittest.TestCase):
    """④ 界面要显示的回合信息。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_info_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg", turn=3)

    def test_exposes_limit_and_bounds(self):
        with open_save(str(self.path)) as save:
            info = save.battle_turns_info()
        self.assertTrue(info["editable"])
        self.assertEqual(info["base_num_turns"], 8)
        self.assertEqual(info["turn"], 3)
        self.assertEqual(info["level"], "hard")
        self.assertEqual(info["extra_turns"], 0)
        self.assertEqual(info["num_turns"], 8)
        self.assertEqual(info["min_objective_turns"], 4)
        self.assertEqual(len(info["objectives"]), 3)
        self.assertEqual(info["objectives"][1]["turns"], 5)
        self.assertEqual(info["objectives"][1]["hold"], 3)

    def test_difficulty_extra_is_reported(self):
        with mock.patch("save_modifier_core.container.difficulty_extra",
                        return_value=5):
            with open_save(str(self.path)) as save:
                info = save.battle_turns_info()
        self.assertEqual(info["extra_turns"], 5)
        self.assertEqual(info["num_turns"], 13)


class NoTurnWriting(unittest.TestCase):
    """⑤ `turn`（当前回合）是 archive 索引键 ⇒ 绝不提供写入。"""

    def test_no_kind_writes_the_current_turn(self):
        from save_modifier_core.edits import EDIT_KINDS
        for kind in EDIT_KINDS:
            if kind in ("battle_total_turns", "battle_objective_turns"):
                continue
            self.assertNotIn("turn", kind,
                             "%s 看起来像能改当前回合" % kind)

    def test_no_edit_factory_for_current_turn(self):
        import save_modifier_core.edits as edits_mod
        names = [n for n in dir(edits_mod.Edit) if not n.startswith("_")]
        for n in names:
            if "turn" in n:
                self.assertIn(n, ("battle_total_turns", "battle_objective_turns"),
                              "出现了疑似「改当前回合」的工厂：%s" % n)


class UndoStack(unittest.TestCase):
    """⑥ 撤销栈能把它撤回去。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_undo_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg")

    def test_undo_restores_everything(self):
        original = self.tmp / "orig.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([
                Edit.battle_total_turns(12),
                Edit.battle_objective_turns(2, 7),
            ])
            self.assertTrue(plan.ok, plan.errors)
            self.assertTrue(save.commit(plan).ok)
            self.assertTrue(save.undo_available())
            res = save.undo()
            self.assertTrue(res.ok, res.errors)
        rep = verify(original, self.path)
        self.assertEqual([], rep.changed, "撤销后应与原存档逐字节一致")


if __name__ == "__main__":
    unittest.main()
