"""U201（集成）：「单位后续还会登场几次」与**游戏自己的算法**逐单位对照。

这是本功能的**验收判据**：
  我们算出的「单位后续还会登场几次」必须与游戏界面上那个
  「剩余场景」**逐单位一致**。

⚠️ **不 import 游戏代码算我们的值** —— 我们的实现只读存档与游戏包；
   游戏代码只用来产出**对照的真值**（两条独立路径，互为验证）。

真值怎么来（实测可行的三条前提）：
  ① 随包 Python 3.14.3 的 magic（`2b0e0d0a`）与游戏 `.pyc` **完全一致**
     ⇒ 游戏字节码能被随包 Python 直接加载；
  ② 游戏的 numpy 是 cp314 扩展 ⇒ 需 `os.add_dll_directory(游戏目录)`；
  ③ 游戏 exe 是 frozen ⇒ `init_paths()` 在 frozen 下 root_dir = exe 所在目录
     （游戏根），非 frozen 会退化成 `lib\` **差一层**；
     且 `_build_package_list` 靠 `STEAM_OWN` 判 DLC 所有权 ⇒
     **无 Steam 会话时所有游戏包都被跳过**，需手动补进 `paths._packages`。

⚠️ 玩家存档**只读**：复制到临时目录再加载，绝不碰玩家存档目录。
没有游戏 / 没有合适存档 ⇒ **跳过**（不是失败）。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

GAME_DIR = Path(r"D:\SteamLibrary\steamapps\common\Unity of Command 2")
GAME_LIB = GAME_DIR / "lib"


def _setup_game():
    """初始化游戏自己的运行环境（返回 `app`）。"""
    sys.dont_write_bytecode = True
    sys.frozen = True
    sys.executable = str(GAME_DIR / "uoc2.exe")
    for d in (GAME_DIR, GAME_LIB, GAME_DIR / "bin" / "win64"):
        try:
            os.add_dll_directory(str(d))
        except Exception:
            pass
    sys.path.insert(0, str(GAME_LIB))

    from uoc2.globals import app
    from uoc2.paths import init_paths
    from uoc2.settings import init_settings
    from uoc2.constants import init_constants

    app.paths = init_paths()
    app.paths.init_packages()
    # 无 Steam 会话时游戏包全被跳过 ⇒ 手动补进去
    gp = Path(app.paths._game_package_dir)
    if gp.is_dir():
        for name in sorted(os.listdir(gp)):
            p = gp / name
            if p.is_dir() and name not in app.paths._packages:
                app.paths._packages.append(p)
    user_dir = os.path.dirname(app.paths.settings_file)
    app.settings, app.settings_rw = init_settings(user_dir)
    app.constants = init_constants()
    return app


def _game_truth(save_path: Path):
    """用游戏自己的代码算出真值 + 存档状态。"""
    tmpdir = tempfile.mkdtemp(prefix="uoc2_truth_")
    dst = os.path.join(tmpdir, save_path.name)
    shutil.copy2(str(save_path), dst)
    try:
        _setup_game()
        from uoc2.state.campaign.campaign import Campaign
        camp = Campaign.load(dst)
        current = camp.get_last_game_scenario_name()
        passed = set(camp.get_saved_games()) | {current}

        class _G:
            pass
        g = _G()
        camp._find_unit_appearances(g, current)
        truth = {int(k): int(v) for k, v in g._unit_appearances.items()}
        state = {
            "campaign_id": camp.campaign_id,
            "current": current,
            "passed": passed,
            "pf": getattr(camp.campaign_doc, "player_faction", None),
            "fronts": {k: {"segment": getattr(v, "segment", None),
                           "played": list(getattr(v, "played_segments", []) or [])}
                       for k, v in camp.in_state.fronts.items()},
        }
        return truth, state
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _candidate_saves():
    """本机真实存档（按内容挑，不看 mtime 顺序）。"""
    from tests._helpers import save_root
    root = save_root()
    out = []
    for sub in ("campaigns", "games"):
        d = root / sub
        if d.is_dir():
            out.extend(sorted(d.glob("*.usg")))
    old = root / "Old Saves"
    if old.is_dir():
        out.extend(sorted(old.rglob("*.usg")))
    return out


class TestAgainstGameTruth(unittest.TestCase):
    """我们的实现 vs 游戏自己的算法 —— 逐单位一致。"""

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏 ⇒ 无法取真值")
        cls.candidates = _candidate_saves()
        if not cls.candidates:
            raise unittest.SkipTest("本机没有真实存档")

    def _check_one(self, save_path: Path):
        from save_modifier_core.appearances import future_appearances
        from save_modifier_core import open_save

        try:
            truth, state = _game_truth(save_path)
        except Exception:
            self.skipTest("游戏读不了这个存档（可能不是战役存档）")
        if not truth:
            self.skipTest("这个存档算不出真值（战役已结束？）")

        # 我们的实现（**只读存档与游戏包，不 import 游戏代码**）
        try:
            with open_save(str(save_path)) as save:
                report = future_appearances(save)
        except Exception as exc:
            self.fail("我们的实现抛异常了：%r" % (exc,))

        ours = {int(k): int(v) for k, v in report.counts.items()}
        keys = set(truth) | set(ours)
        diffs = [(k, truth.get(k), ours.get(k))
                 for k in sorted(keys) if truth.get(k) != ours.get(k)]
        self.assertEqual(
            diffs, [],
            "存档 %s：与游戏真值不一致 %d 处（真值 %d 个单位 / 我们 %d 个）"
            % (save_path.name, len(diffs), len(truth), len(ours)))

    def test_west_save_matches_game(self):
        """西线存档（`tester-overlord.usg` 等）—— 基准样本。"""
        for name in ("tester-overlord.usg", "west-Conference4-1.usg",
                     "Stalingrad.usg", "barbarossa.usg"):
            p = next((s for s in self.candidates if s.name == name), None)
            if p is None:
                continue
            with self.subTest(save=name):
                self._check_one(p)
            return
        self.skipTest("本机没有西线/斯大林格勒/巴巴罗萨存档")

    def test_all_campaign_saves_match_game(self):
        """所有**战役存档**逐个对照（战役页要显示的就是它们）。"""
        checked = 0
        for p in self.candidates:
            if p.parent.name != "campaigns":
                continue
            try:
                with self.subTest(save=p.name):
                    self._check_one(p)
                checked += 1
            except unittest.SkipTest:
                continue
        if checked == 0:
            self.skipTest("没有可对照的战役存档")


if __name__ == "__main__":
    unittest.main()
