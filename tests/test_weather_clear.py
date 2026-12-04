# -*- coding: utf-8 -*-
"""护栏：`battle_clear_weather` —— 一键清除战斗里的恶劣天气（雪/泥 → 正常 dry）。

**为什么要有**（研究见 `docs/回合数修改-可行性研究.md` 第二十六节）：

* 存档里��天气 = `games/<场景>/weather.npz`：**一个 zip**，里面放一个
  `weather.npy`（dtype `|u1`，shape = 地图行列），**每格一个天气 id**
  （`0=dry / 1=snow / 2=mud`，游戏自己的 `weather_types`）；
* 网格在**部署阶段开始时生成一次**，之后不再重算
  ⇒ **直接改存档里的网格 = 改战斗中的天气**；
* ⚠️ **archive 内层快照里也有一份 `weather.npz`** ⇒ 不同步改的话，
  游戏内一撤销就把恶劣天气带回来（与 `base_num_turns` 同一个坑）；
* ⚠️ `.npz` 就是 zip + `.npy` ⇒ **不需要 numpy** 也能改（头不变、逐字节改数据段）。

**这些测试守着**
① 战斗层网格里所有非 dry 的格子都变成 dry（shape 不变）；
② **archive 内层快照同步改**；
③ 只改两个条目（`weather.npz` + `archive`），其余逐字节不变；
④ 已经没有恶劣天气时**幂等**（不写盘、不报错）；
⑤ 撤销栈能把它撤回去；
⑥ 界面用的天气统计与核心库**同一份口径**；
⑦ 写盘白名单放行战斗层的 `weather.npz`（否则 plan 直接报错）。
"""

import io
import shutil
import struct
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
from save_modifier_core.weather import (  # noqa: E402
    clear_bad_weather, read_weather_grid, weather_counts)

from ._fixtures import dump, make_save  # noqa: E402

STAMP = (2026, 1, 2, 3, 4, 6)

#: 4×3 的小网格：0=dry，1=snow，2=mud
CELLS = [0, 0, 1, 2,
         0, 1, 2, 0,
         2, 0, 0, 0]
SHAPE = (3, 4)


def make_npz(cells, shape=SHAPE) -> bytes:
    """造一个游戏那种 `.npz`（zip 里放一个 `|u1` 的 `weather.npy`）。"""
    header = ("{'descr': '|u1', 'fortran_order': False, 'shape': (%d, %d), }"
              % shape)
    # numpy 写端会把头补到 64 字节对齐（读端只看 header_len，对齐不是必需）
    pad = (64 - (10 + len(header) + 1) % 64) % 64
    header = header + " " * pad + "\n"
    npy = (b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header))
           + header.encode("latin1") + bytes(cells))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        zi = zipfile.ZipInfo("weather.npy", date_time=STAMP)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.external_attr = 0o600 << 16
        zi.create_system = 0
        z.writestr(zi, npy)
    return buf.getvalue()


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


def make_weather_save(path: Path, *, cells=None, snapshot_cells=None):
    if cells is None:
        cells = CELLS
    if snapshot_cells is None:
        snapshot_cells = CELLS
    archive = _inner({
        "turn_01_phase_00_allies": {
            "main.yml": dump({"ar_ord": 10, "base_num_turns": 8, "phase": 0,
                              "turn": 1, "turn_len": 3}),
            "weather.npz": make_npz(snapshot_cells),
            "ar_list.yml": dump([{"ar_ord": 0, "ar_type": "start_turn"}]),
        },
    })
    return make_save(
        path,
        main_overrides={"level": "hard"},
        battle_overrides={"base_num_turns": 8, "turn": 1, "phase": 0,
                          "completed": False, "outcome_status": False,
                          "weather_hint": "dry"},
        extra_entries={
            "games/avalanche/weather.npz": make_npz(cells),
            "games/avalanche/archive": archive,
        })


def _live_weather(path: Path):
    with zipfile.ZipFile(path) as z:
        return read_weather_grid(z.read("games/avalanche/weather.npz"))


def _snap_weather(path: Path):
    with zipfile.ZipFile(path) as z:
        raw = z.read("games/avalanche/archive")
    with zipfile.ZipFile(io.BytesIO(raw)) as inner:
        for n in inner.namelist():
            if n.endswith("weather.npz"):
                return read_weather_grid(inner.read(n))
    return None


class ClearWeather(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="clear_weather_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_weather_save(self.tmp / "s.usg")

    def test_battle_grid_becomes_all_dry(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        shape, body = _live_weather(self.path)
        self.assertEqual(SHAPE, shape)          # shape 不变
        self.assertEqual(set(body), {0})         # 全 dry

    def test_archive_snapshot_is_synced(self):
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        shape, body = _snap_weather(self.path)
        self.assertEqual(SHAPE, shape)
        self.assertEqual(set(body), {0})

    def test_only_two_entries_change(self):
        original = self.tmp / "orig.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        rep = verify(original, self.path)
        self.assertEqual({"games/avalanche/weather.npz",
                          "games/avalanche/archive"}, set(rep.changed))
        self.assertFalse(rep.reordered)
        self.assertEqual([], rep.added)

    def test_already_clean_is_idempotent(self):
        """没有恶劣天气时**不改盘、不报错**。"""
        p = make_weather_save(self.tmp / "clean.usg", cells=[0] * 12,
                               snapshot_cells=[0] * 12)
        original = self.tmp / "clean_orig.usg"
        shutil.copy2(p, original)
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
            self.assertTrue(plan.ok, plan.errors)
            save.commit(plan)
        self.assertEqual([], verify(original, p).changed)

    def test_undo_restores(self):
        original = self.tmp / "orig2.usg"
        shutil.copy2(self.path, original)
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
            self.assertTrue(plan.ok, plan.errors)
            self.assertTrue(save.commit(plan).ok)
            self.assertTrue(save.undo_available())
            self.assertTrue(save.undo().ok)
        self.assertEqual([], verify(original, self.path).changed)

    def test_whitelist_allows_the_weather_entry(self):
        """`weather.npz` 必须在写盘白名单里（否则 plan 会报「不允许写入」）。"""
        with open_save(str(self.path)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
        self.assertNotIn("不允许写入", " ".join(plan.errors))

    def test_not_in_battle_is_refused(self):
        p = make_save(self.tmp / "nobattle.usg",
                      main_overrides={"in_state": {"scenario": None}})
        with open_save(str(p)) as save:
            plan = save.plan_edit([Edit.battle_clear_weather()])
        self.assertFalse(plan.ok)


class WeatherInfo(unittest.TestCase):
    """界面显示的天气统计与核心库口径一致。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="clear_weather_info_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = make_weather_save(self.tmp / "s.usg")

    def test_info_counts_match(self):
        with open_save(str(self.path)) as save:
            info = save.battle_turns_info()
            raw = save.read_bytes("%s/weather.npz" % save.battle_dir())
        counts = weather_counts(raw)
        self.assertEqual(counts["dry"], info["weather"]["dry"])
        self.assertEqual(counts["snow"], info["weather"]["snow"])
        self.assertEqual(counts["mud"], info["weather"]["mud"])
        self.assertEqual(counts["bad"], info["weather"]["bad"])
        self.assertEqual(2, info["weather"]["snow"])
        self.assertEqual(3, info["weather"]["mud"])
        self.assertEqual(5, info["weather"]["bad"])


class WeatherModule(unittest.TestCase):
    """`.npz` 读写本身（不需要 numpy）。"""

    def test_counts(self):
        raw = make_npz(CELLS)
        c = weather_counts(raw)
        self.assertEqual(12, c["total"])
        self.assertEqual(7, c["dry"])
        self.assertEqual(2, c["snow"])
        self.assertEqual(3, c["mud"])
        self.assertEqual(5, c["bad"])

    def test_clear_keeps_shape_and_header(self):
        raw = make_npz(CELLS)
        new_raw, cleared = clear_bad_weather(raw)
        self.assertEqual(5, cleared)
        shape, body = read_weather_grid(new_raw)
        self.assertEqual(SHAPE, shape)
        self.assertEqual(bytes(12), body)
        # 头（magic + 头长）保持不变 ⇒ numpy 读得动
        with zipfile.ZipFile(io.BytesIO(raw)) as z1, \
                zipfile.ZipFile(io.BytesIO(new_raw)) as z2:
            self.assertEqual(z1.namelist(), z2.namelist())
            self.assertEqual(z1.read("weather.npy")[:10],
                             z2.read("weather.npy")[:10])


if __name__ == "__main__":
    unittest.main()
