# -*- coding: utf-8 -*-
"""护栏：`battle_objective_reset` —— 把「占领过又丢失」的目标改回未决。

**规则**（用户 2026-12-04 定，研究文档 §25）：只有「要求 X 回合占领并守住」的目标，
玩家占领过又丢失、且**期限未过**（当前回合 Z < X）时，才允许把它重置回
「从未被玩家占领过」。**不满足 ⇒ 直接拒绝**（不解锁太多规则）。

**这些测试守着**
① 六条判定各自都会拒绝（没判失败 / 主要目标 / 从未被占领 / 不是占领并守住 /
   不需坚守 / 无期限 / 期限已过）；
② 放行时字段真的改成「从未被占领」：`state`/`end_turn_state` → 0、
   `turn_captured`/`earned` → null、**`model._taken` → 0**；
③ **archive 内层快照同步改**（否则游戏内一撤销就静默回退）；
④ 声望/分数**不动**（丢失时 `_set_uncaptured` 已经扣回）；
⑤ 写盘后除那两个条目外整包逐字节不变；撤销栈能撤回去；
⑥ 界面用的 `battle_turns_info` 与核心库**同一份口径**（`resettable` / `reset_reason`）。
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


def _inner(snapshots):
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


def _objective(oid=1, state=2, end_turn_state=3, taken=4, turns=7, hold=3,
               primary=False, mtype="take_hold"):
    """一条「占领过又丢失」的目标（`state=2`、`_taken=4` 表示第 4 回合被占领过）。"""
    model = {"type": mtype, "turns": turns, "hold": hold, "uv": [10, 20]}
    if taken is not None:
        model["_taken"] = taken
    return {
        "id": oid, "faction": "axis", "player_faction": "allies",
        "primary": primary, "state": state, "end_turn_state": end_turn_state,
        "earned": None, "turn_captured": None,
        "name_brief": "id_obj_%d" % oid, "name_full": None,
        "description": None,
        "model": model,
        "reward": {"type": "token", "token": "tok_%d" % oid},
    }


def make_reset_save(path: Path, *, objectives=None, turn=1, base=8,
                    snapshot_objectives=None):
    """造一个「战斗进行中」的存档：战斗层 objectives.yml + archive 内层快照。"""
    if objectives is None:
        objectives = [_objective()]
    if snapshot_objectives is None:
        snapshot_objectives = [dict(o) for o in objectives]
    archive = _inner({
        "turn_01_phase_00_allies": {
            "main.yml": dump({"ar_ord": 10, "base_num_turns": base, "phase": 0,
                              "turn": turn, "turn_len": 3}),
            "objectives.yml": dump(snapshot_objectives),
            "ar_list.yml": dump([{"ar_ord": 0, "ar_type": "start_turn"}]),
        },
    })
    return make_save(
        path,
        main_overrides={"level": "hard"},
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


def _objectives_of(path: Path):
    with zipfile.ZipFile(path) as z:
        import yaml
        return yaml.safe_load(z.read("games/avalanche/objectives.yml"))


class ResetAllowed(unittest.TestCase):
    """① 放行时字段真的改成「从未被占领过」。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="objective_reset_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_reset_save(self.tmp / "s.usg")

    def test_fields_are_reset(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(1)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        objs = _objectives_of(self.path)
        o = objs[0]
        self.assertEqual(o["state"], 0)
        self.assertEqual(o["end_turn_state"], 0)
        self.assertIsNone(o["turn_captured"])
        self.assertIsNone(o["earned"])
        self.assertEqual(o["model"]["_taken"], 0)

    def test_archive_snapshot_is_synced(self):
        """内层快照也要改 —— 否则游戏内一撤销就静默回退。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(1)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        inner = _read_inner(self.path)
        import yaml
        for name in inner.namelist():
            if not name.endswith("/objectives.yml"):
                continue
            o = yaml.safe_load(inner.read(name))[0]
            self.assertEqual(o["state"], 0, name)
            self.assertEqual(o["end_turn_state"], 0, name)
            self.assertEqual(o["model"]["_taken"], 0, name)

    def test_only_two_entries_change(self):
        original = self.tmp / "orig.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(1)])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        rep = verify(original, self.path)
        self.assertEqual({"games/avalanche/objectives.yml",
                          "games/avalanche/archive"}, set(rep.changed))
        self.assertFalse(rep.reordered)
        self.assertEqual([], rep.added)

    def test_undo_restores(self):
        original = self.tmp / "orig2.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(1)])
            self.assertTrue(plan.ok, plan.errors)
            self.assertTrue(save.commit(plan).ok)
            self.assertTrue(save.undo_available())
            self.assertTrue(save.undo().ok)
        self.assertEqual([], verify(original, self.path).changed)

    def test_unknown_objective_is_refused(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(99)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("99" in e for e in plan.errors), plan.errors)


class ResetRefusals(unittest.TestCase):
    """② 六条判定各自都要拒绝。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="objective_reset_refuse_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _plan(self, **kw):
        p = make_reset_save(self.tmp / ("s%s.usg" % len(kw)), **kw)
        with open_save(str(p)) as save:
            return save.plan_edit([Edit.battle_objective_reset(1)])

    def test_not_failed_is_refused(self):
        plan = self._plan(objectives=[_objective(state=0, end_turn_state=0)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("没有判失败" in e for e in plan.errors), plan.errors)

    def test_primary_is_refused(self):
        plan = self._plan(objectives=[_objective(primary=True)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("主要目标" in e for e in plan.errors), plan.errors)

    def test_never_captured_is_refused(self):
        plan = self._plan(objectives=[_objective(taken=None)])
        self.assertFalse(plan.ok)
        self.assertTrue(any("从来没有被占领过" in e for e in plan.errors),
                        plan.errors)
        plan = self._plan(objectives=[_objective(taken=0)])
        self.assertFalse(plan.ok)

    def test_not_take_hold_is_refused(self):
        plan = self._plan(objectives=[_objective(mtype="take")])
        self.assertFalse(plan.ok)
        self.assertTrue(any("占领并守住" in e for e in plan.errors), plan.errors)

    def test_no_hold_is_refused(self):
        for hold in (-1, 0):
            plan = self._plan(objectives=[_objective(hold=hold)])
            self.assertFalse(plan.ok, "hold=%d 应被拒绝" % hold)
            self.assertTrue(any("坚守" in e for e in plan.errors), plan.errors)

    def test_no_deadline_is_refused(self):
        for turns in (0, -1):
            plan = self._plan(objectives=[_objective(turns=turns)])
            self.assertFalse(plan.ok, "turns=%d 应被拒绝" % turns)

    def test_deadline_passed_is_refused(self):
        plan = self._plan(objectives=[_objective(turns=7)], turn=7)
        self.assertFalse(plan.ok)
        self.assertTrue(any("期限已经过了" in e for e in plan.errors), plan.errors)

    def test_not_in_battle_is_refused(self):
        p = make_save(self.tmp / "nobattle.usg",
                      main_overrides={"in_state": {"scenario": None}})
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_objective_reset(1)])
        self.assertFalse(plan.ok)


class InfoMatchesCore(unittest.TestCase):
    """③ 界面显示的「能不能重置」与核心库放行条件必须一致。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="objective_reset_info_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_info_reports_resettable(self):
        p = make_reset_save(self.tmp / "ok.usg")
        with open_save(str(p)) as save:
            info = save.battle_turns_info()
        o = info["objectives"][0]
        self.assertTrue(o["resettable"], o["reset_code"])
        self.assertEqual(o["reset_code"], "")
        self.assertFalse(o["captured"])       # state=2 ⇒ captured 为假
        self.assertEqual(o["taken"], 4)

    def test_info_reports_reason_when_not_resettable(self):
        p = make_reset_save(self.tmp / "no.usg",
                            objectives=[_objective(taken=None)])
        with open_save(str(p)) as save:
            info = save.battle_turns_info()
        o = info["objectives"][0]
        self.assertFalse(o["resettable"])
        self.assertEqual(o["reset_code"], "never_captured")

    def test_info_and_core_agree(self):
        """界面说能重置 ⇒ 核心库必须真放行（反之亦然）。"""
        cases = [
            (dict(), True),
            (dict(state=0, end_turn_state=0), False),
            (dict(primary=True), False),
            (dict(taken=None), False),
            (dict(mtype="take"), False),
            (dict(hold=0), False),
            (dict(turns=0), False),
        ]
        for i, (kw, expect_ok) in enumerate(cases):
            p = make_reset_save(self.tmp / ("c%d.usg" % i),
                                objectives=[_objective(**kw)])
            with open_save(str(p)) as save:
                info = save.battle_turns_info()
                plan = save.plan_edit([Edit.battle_objective_reset(1)])
            self.assertEqual(expect_ok, info["objectives"][0]["resettable"],
                             "界面口径与预期不符：%r" % kw)
            self.assertEqual(expect_ok, plan.ok,
                             "核心库与界面口径不一致：%r / %r" % (kw, plan.errors))


if __name__ == "__main__":
    unittest.main()
