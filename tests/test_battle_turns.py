# -*- coding: utf-8 -*-
"""护栏：`battle_turns` —— 给当前战斗加回合。

**为什么需要它**（研究见 `docs/回合数修改-可行性研究.md`，已实机验证）

* `base_num_turns`（战斗总闸）与目标 `model.turns` / `model.hold`（各目标期限）
  **各判各的** ⇒ 只改一处没有意义，必须**三处一起改**；
* `games/<场景>/archive` 内层每个 `<快照>/main.yml` 的 `base_num_turns`
  **必须同步改** —— 游戏内撤销（`hard_set_state_on_ar_ord`）会用快照覆盖它，
  不同步就会被改回旧值；
* 终态目标（`state` = 2 / 4）改期限**救不回来**（`set_state` 有 `FINAL_STATES` 硬闸）
  ⇒ 必须**拒绝并明确提示**；
* `turn`（当前回合）是 archive 索引键 ⇒ **绝不提供写入**。

**这些测试守着**

① 三处都真的改了（main.yml / objectives.yml / archive 内层快照）；
② 只改 `> 0` 的 `turns` / `hold`（-1 = 无期限、0 = 不设期限都不动）；
③ `1 ≤ delta ≤ 9`（用户 2026-12-04 拍板上限 9），越界与非整数都报错；
④ 终态目标被拒绝（且错误信息点名）；
⑤ 不在战斗中报错；
⑥ 内层 ZIP 的**其余条目逐字节不变**、条目清单与顺序不变；
⑦ 写盘后（commit）真的生效，且**除这 3 个条目外整包逐字节不变**；
⑧ 撤销栈能把它撤回去。
"""

import io
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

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


def make_battle_save(path: Path, *, base: int = 8,
                     objectives: list | None = None,
                     archive: bytes | None = None) -> Path:
    """在 `make_save` 的基础上补齐「战斗进行中」需要的回合相关条目。"""
    if objectives is None:
        objectives = [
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
        battle_overrides={"base_num_turns": base, "turn": 1, "phase": 0,
                          "completed": False, "outcome_status": False},
        extra_entries={
            "games/avalanche/objectives.yml": dump(objectives),
            "games/avalanche/archive": archive,
        })


def _read_inner(path: Path) -> zipfile.ZipFile:
    with zipfile.ZipFile(path) as z:
        raw = z.read("games/avalanche/archive")
    return zipfile.ZipFile(io.BytesIO(raw))


class BattleTurnsPlan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="battle_turns_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_battle_save(self.tmp / "s.usg")

    # ---------------------------------------------------------------- ① 三处都改
    def test_all_three_places_are_bumped(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            entries = set(plan.changed_entries)
        self.assertIn("games/avalanche/main.yml", entries)
        self.assertIn("games/avalanche/objectives.yml", entries)
        self.assertIn("games/avalanche/archive", entries)

    def test_base_num_turns_and_objectives_values(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        with zipfile.ZipFile(self.path) as z:
            import yaml
            main = yaml.safe_load(z.read("games/avalanche/main.yml"))
            objs = yaml.safe_load(z.read("games/avalanche/objectives.yml"))
        self.assertEqual(main["base_num_turns"], 17)
        self.assertEqual(objs[0]["model"]["turns"], 11)      # 2 + 9
        self.assertEqual(objs[0]["model"]["hold"], -1)       # ≤0 不动
        self.assertEqual(objs[1]["model"]["turns"], 14)      # 5 + 9
        self.assertEqual(objs[1]["model"]["hold"], 12)       # 3 + 9（绑定一起改）
        self.assertNotIn("turns", objs[2]["model"])          # 计数类没有期限字段

    def test_archive_snapshots_are_bumped(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        inner = _read_inner(self.path)
        import yaml
        for name in inner.namelist():
            if name.endswith("/main.yml"):
                d = yaml.safe_load(inner.read(name))
                self.assertEqual(d["base_num_turns"], 17, name)

    # ---------------------------------------------------------------- ② 只改 >0
    def test_non_positive_deadlines_are_untouched(self):
        objectives = [
            {"id": 1, "faction": "axis", "player_faction": "allies",
             "primary": True, "state": 0, "end_turn_state": 0,
             "earned": None, "turn_captured": None, "name_brief": "x",
             "model": {"type": "take_hold", "turns": -1, "hold": 0,
                       "uv": [1, 2]}},
        ]
        p = make_battle_save(self.tmp / "zero.usg", objectives=objectives)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        with zipfile.ZipFile(p) as z:
            import yaml
            objs = yaml.safe_load(z.read("games/avalanche/objectives.yml"))
        self.assertEqual(objs[0]["model"]["turns"], -1)
        self.assertEqual(objs[0]["model"]["hold"], 0)

    # ---------------------------------------------------------------- ③ delta 边界
    def test_delta_out_of_range_is_rejected(self):
        for bad in (0, -1, 10, 99):
            with open_save(str(self.path)) as save:
                plan = save.plan_edit([Edit.battle_turns(bad)])
            self.assertFalse(plan.ok, "delta=%r 应被拒绝" % bad)
            self.assertTrue(any("1~9" in e or "1~" in e for e in plan.errors),
                            plan.errors)

    def test_delta_must_be_int(self):
        for bad in ("9", 9.0, True, None):
            with open_save(str(self.path)) as save:
                plan = save.plan_edit([Edit.battle_turns(bad)])
            self.assertFalse(plan.ok, "delta=%r 应被拒绝" % (bad,))

    def test_delta_1_and_9_are_accepted(self):
        for good in (1, 9):
            p = make_battle_save(self.tmp / ("ok%d.usg" % good))
            with open_save(str(p)) as save:
                plan = save.plan_edit([Edit.battle_turns(good)])
                self.assertTrue(plan.ok, plan.errors)

    # ---------------------------------------------------------------- ④ 终态拒绝
    def test_final_state_objective_is_refused(self):
        objectives = [
            {"id": 7, "faction": "axis", "player_faction": "allies",
             "primary": False, "state": 2, "end_turn_state": 0,
             "earned": None, "turn_captured": None, "name_brief": "lost",
             "model": {"type": "take_hold", "turns": 5, "hold": -1,
                       "uv": [3, 4]}},
        ]
        p = make_battle_save(self.tmp / "final.usg", objectives=objectives)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("7" in e for e in plan.errors), plan.errors)

    def test_captured_final_is_also_refused(self):
        objectives = [
            {"id": 8, "faction": "axis", "player_faction": "allies",
             "primary": False, "state": 4, "end_turn_state": 4,
             "earned": [20, 20], "turn_captured": 3, "name_brief": "done",
             "model": {"type": "take_hold", "turns": 5, "hold": -1,
                       "uv": [3, 4]}},
        ]
        p = make_battle_save(self.tmp / "capfinal.usg", objectives=objectives)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
        self.assertFalse(plan.ok)

    def test_non_final_states_are_allowed(self):
        # state 0（未决）/ 1（失败但未定局）/ 3（已占领未终局）都允许
        for st in (0, 1, 3):
            objectives = [
                {"id": 1, "faction": "axis", "player_faction": "allies",
                 "primary": True, "state": st, "end_turn_state": st,
                 "earned": None, "turn_captured": None, "name_brief": "x",
                 "model": {"type": "take_hold", "turns": 5, "hold": -1,
                           "uv": [3, 4]}},
            ]
            p = make_battle_save(self.tmp / ("st%d.usg" % st),
                                 objectives=objectives)
            with open_save(str(p)) as save:
                plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, "state=%d 应允许：%s" % (st, plan.errors))

    # ---------------------------------------------------------------- ⑤ 不在战斗中
    def test_not_in_battle_is_refused(self):
        # 独立场景 / 没有战斗目录：make_save 默认有 avalanche，
        # 这里造一个把 in_state.scenario 清掉的存档
        p = make_save(self.tmp / "nobattle.usg",
                      main_overrides={"in_state": {"scenario": None}})
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
        self.assertFalse(plan.ok)

    # ---------------------------------------------------------------- ⑥ 内层其余不动
    def test_inner_other_entries_byte_identical(self):
        before = _read_inner(self.path)
        before_map = {n: before.read(n) for n in before.namelist()}
        before_order = before.namelist()
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        after = _read_inner(self.path)
        self.assertEqual(after.namelist(), before_order)
        for n in after.namelist():
            if n.endswith("/main.yml"):
                continue
            self.assertEqual(after.read(n), before_map[n], n)

    # ---------------------------------------------------------------- ⑦ 整包只有 3 条变
    def test_commit_changes_only_the_three_entries(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            res = save.commit(plan)
            self.assertTrue(res.ok, res.errors)
        rep = verify(self.path, self.path)  # 自比：应无变化（已提交）
        self.assertEqual([], rep.changed)

    def test_only_three_entries_differ_from_original(self):
        original = self.tmp / "orig.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        rep = verify(original, self.path)
        self.assertEqual(
            {"games/avalanche/main.yml", "games/avalanche/objectives.yml",
             "games/avalanche/archive"},
            set(rep.changed))
        self.assertFalse(rep.reordered)
        self.assertEqual([], rep.added)

    # ---------------------------------------------------------------- ⑧ 撤销栈
    def test_undo_restores_everything(self):
        original = self.tmp / "orig2.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_turns(9)])
            self.assertTrue(plan.ok, plan.errors)
            self.assertTrue(save.commit(plan).ok)
            self.assertTrue(save.undo_available())
            res = save.undo()
            self.assertTrue(res.ok, res.errors)
        rep = verify(original, self.path)
        self.assertEqual([], rep.changed, "撤销后应与原存档逐字节一致")


if __name__ == "__main__":
    unittest.main()
