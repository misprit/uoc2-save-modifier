"""⚠️ **只读守卫**（2026-12-06 事故后新增）
   本测试读**游戏安装目录**（游戏自己的 Campaign 代码 + 战役文档）⇒
   跑前跑后对游戏目录做**快照比对**，不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
U201（集成）：「单位后续还会登场几次」与**游戏自己的算法**逐单位对照。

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
     （游戏根），非 frozen 会退化成 lib\\ **差一层**；
     且 `_build_package_list` 靠 `STEAM_OWN` 判 DLC 所有权 ⇒
     **无 Steam 会话时所有游戏包都被跳过**，需手动补进 `paths._packages`。

⚠️ 玩家存档**只读**：复制到临时目录再加载，绝不碰玩家存档目录。
没有游戏 / 没有合适存档 ⇒ **跳过**（不是失败）。
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

# ---- 只读守卫（2026-12-06 事故后新增）----
sys.path.insert(0, str(REPO / "docs" / "证据脚本"))
from _guard import (ReadonlyViolation, diff_snapshots,  # noqa: E402
                    snapshot)

GAME_DIR = Path(r"D:\SteamLibrary\steamapps\common\Unity of Command 2")
GAME_LIB = GAME_DIR / "lib"


def _strict_guard_paths(target: Path) -> list:
    """我们**绝不能**写的路径（严格守卫）。

    2026-12-06 收窄（用户拍板）：原先守**整个**游戏安装目录，但这个目录是
    兄弟 mod 项目的开发现场 —— 实测 19:02:13–19:02:24 有安装器往
    `lib/uoc2/state/game/` 写入 `undo_*.pyc` / `mod_bootstrap.pyc` /
    `preview_*.pyc`（`CreationTime` 落在我们运行窗口内、`LastWriteTime`
    保留自 mod 构建时间）⇒ 守卫被**外部**改动触发，套件无辜变红。

    严格集合 = 我们真正会碰、且碰坏就不可逆的东西：
      * `_packages/*/data/campaigns` —— 战役数据（事故现场：
        `SerializationDirectory` 默认写模式会清空 `west.usc`）；
      * `lib/tools` —— `SerializationDirectory` 自己的代码；
      * `lib/uoc2/state/{campaign,scenario,gamelike}` —— 我们 import 的战役代码。

    其余（`lib/uoc2/state/game/**`、`_packages/*/config/**` 等 mod 领地）
    **只记录、不失败**。
    """
    out = []
    pkgs = target / "_packages"
    if pkgs.is_dir():
        for pkg in sorted(pkgs.iterdir()):
            d = pkg / "data" / "campaigns"
            if d.is_dir():
                out.append(d)
    for rel in ("lib/tools", "lib/uoc2/state/campaign",
                "lib/uoc2/state/scenario", "lib/uoc2/state/gamelike"):
        d = target / rel
        if d.is_dir():
            out.append(d)
    return out


class ReadOnlyGameDirMixin:
    """把「读游戏目录」的测试**类**纳入只读守卫。

    ⚠️ 事故背景：构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
    （默认 `'w'` ⇒ `remove_and_create` ⇒ 清空目录内容且不可逆）
    ⇒ 本类在每个用例**前后**对**严格路径**做快照比对，
    **一旦被改动就立刻失败并报告**。

    ⚠️ 用 `addCleanup` 而不是 `tearDown` ⇒ 即使用例 `skipTest`
    也会执行比对（快照已经取过了）。

    ⚠️ `guard_target` 可被子类覆盖（便于在**临时目录**里自测本守卫），
    默认是游戏安装目录。
    """

    #: 被守护的目录（默认游戏安装目录）
    guard_target = GAME_DIR

    def setUp(self):
        self._strict_paths = _strict_guard_paths(self.guard_target)
        self._strict_before = {str(p): snapshot(str(p))
                               for p in self._strict_paths}
        self._all_before = snapshot(str(self.guard_target))
        self.addCleanup(self._assert_game_dir_unchanged)

    def _assert_game_dir_unchanged(self):
        problems = []
        for p in self._strict_paths:
            after = snapshot(str(p))
            d = diff_snapshots(self._strict_before[str(p)], after)
            if d:
                problems.append("路径 %s 被改动：%s" % (p, "；".join(d)))
        if problems:
            raise AssertionError(
                "⛔ 只读守卫触发：**严格路径**被改动（我们不该写它们）！\n  "
                + "\n  ".join(problems))
        # 其余路径只记录：兄弟 mod 装/卸不算我们的事
        d = diff_snapshots(self._all_before, snapshot(str(self.guard_target)))
        if d:
            sys.stderr.write(
                "[守卫提示] %s 的**非严格**路径有变化（通常是兄弟 mod "
                "安装/卸载，不算失败）：%s\n"
                % (self.guard_target, "；".join(d[:5])))


class TestReadOnlyGuardScope(unittest.TestCase):
    """守卫范围自测（**临时目录**里做，绝不碰游戏目录）。

    判据：严格路径被改 ⇒ 必须失败；mod 领地被改 ⇒ 只提示、不失败。
    """

    @staticmethod
    def _tree(root: Path):
        camp = root / "_packages" / "base" / "data" / "campaigns" / "west.usc"
        camp.mkdir(parents=True)
        (camp / "units.yml").write_text("x", encoding="utf-8")
        mod = root / "lib" / "uoc2" / "state" / "game"
        mod.mkdir(parents=True)
        (mod / "undo_action.pyc").write_text("y", encoding="utf-8")
        return camp, mod

    @staticmethod
    def _rewrite(path: Path, text: str):
        """改写文件并**显式推后 mtime**。

        ⚠️ 守卫靠 mtime 判定改动；「刚建的文件立刻覆写」可能落在同一个时钟
        tick 内 ⇒ mtime 不变 ⇒ 守卫检测不到（2026-12-06 全量跑时实测偶发）。
        """
        path.write_text(text, encoding="utf-8")
        st = path.stat()
        os.utime(path, (st.st_atime + 10, st.st_mtime + 10))

    @staticmethod
    def _case(root: Path):
        cls = type("_T", (ReadOnlyGameDirMixin, unittest.TestCase),
                   {"guard_target": root, "runTest": lambda self: None})
        t = cls()
        t.setUp()
        return t

    def test_campaign_data_change_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            camp, _mod = self._tree(root)
            t = self._case(root)
            self._rewrite(camp / "units.yml", "被改了")
            with self.assertRaises(AssertionError):
                t._assert_game_dir_unchanged()

    def test_mod_territory_change_does_not_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _camp, mod = self._tree(root)
            t = self._case(root)
            self._rewrite(mod / "undo_action.pyc", "被 mod 覆盖")
            buf = io.StringIO()
            with contextlib.redirect_stderr(buf):
                t._assert_game_dir_unchanged()   # 不抛 = 通过
            msg = buf.getvalue()
            # 必须**只提示**（mod 领地被改不算失败），且提示要写清是哪个目录
            self.assertIn("undo_action.pyc", msg)
            self.assertIn(str(root), msg)

    def test_strict_paths_cover_campaign_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._tree(root)
            paths = [str(p) for p in _strict_guard_paths(root)]
            self.assertTrue(any("campaigns" in p for p in paths),
                            "严格守卫必须包含战役数据：%s" % paths)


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


def _assert_matches_game(testcase, save_path: Path):
    """我们的实现 vs 游戏真值 —— 逐单位必须一致（调用方提供 `testcase`）。"""
    from save_modifier_core.appearances import future_appearances
    from save_modifier_core import open_save

    try:
        truth, state = _game_truth(save_path)
    except Exception:
        testcase.skipTest("游戏读不了这个存档（可能不是战役存档）")
    if not truth:
        testcase.skipTest("这个存档算不出真值（战役已结束？）")

    # 我们的实现（**只读存档与游戏包，不 import 游戏代码**）
    try:
        with open_save(str(save_path)) as save:
            report = future_appearances(save)
    except Exception as exc:
        testcase.fail("我们的实现抛异常了：%r" % (exc,))

    ours = {int(k): int(v) for k, v in report.counts.items()}
    keys = set(truth) | set(ours)
    diffs = [(k, truth.get(k), ours.get(k))
             for k in sorted(keys) if truth.get(k) != ours.get(k)]
    testcase.assertEqual(
        diffs, [],
        "存档 %s：与游戏真值不一致 %d 处（真值 %d 个单位 / 我们 %d 个）"
        % (save_path.name, len(diffs), len(truth), len(ours)))


def _campaign_id_of(save_path: Path):
    """存档的 `campaign_id`（读不了 ⇒ None）。"""
    from save_modifier_core import open_save
    try:
        with open_save(str(save_path)) as save:
            return str((save.root_main() or {}).get("campaign_id") or "") or None
    except Exception:
        return None


class TestAgainstGameTruth(ReadOnlyGameDirMixin, unittest.TestCase):
    """我们的实现 vs 游戏自己的算法 —— 逐单位一致。"""

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏 ⇒ 无法取真值")
        cls.candidates = _candidate_saves()
        if not cls.candidates:
            raise unittest.SkipTest("本机没有真实存档")

    def _check_one(self, save_path: Path):
        _assert_matches_game(self, save_path)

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


class TestEverySaveAgainstGame(ReadOnlyGameDirMixin, unittest.TestCase):
    """**全部**可读存档（战役存档 + `games/` + `Old Saves/`）逐个与游戏对拍。

    ⚠️ 2026-12-06 新增的护栏：原 `test_all_campaign_saves_match_game` 只扫
    `campaigns/` 目录，而 **DLC 战役存档在 `Old Saves/<战役>/` 下** ⇒
    「升级传播」这条路径（只有 DLC 战役有 int→int 段级映射）**一直没被对拍覆盖**，
    旧实现因此带着一个真 bug（把整条战线所有段的升级对都算进去）。
    """

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏 ⇒ 无法取真值")
        cls.candidates = _candidate_saves()
        if not cls.candidates:
            raise unittest.SkipTest("本机没有真实存档")

    def test_every_readable_save_matches_game(self):
        checked = 0
        for p in self.candidates:
            try:
                with self.subTest(save=p.name, dir=p.parent.name):
                    _assert_matches_game(self, p)
                checked += 1
            except unittest.SkipTest:
                continue
        if checked == 0:
            self.skipTest("没有可对照的存档")
        # 至少要覆盖到一个 DLC 战役，否则这条护栏等于没加
        dlc = [p for p in self.candidates
               if _campaign_id_of(p) not in ("west", "barbarossa", "stalingrad",
                                             "france", "tutorial", None)]
        if not dlc:
            self.skipTest("本机没有 DLC 战役存档 ⇒ 升级传播仍无对拍覆盖")


class TestVariantSelectionAgainstGame(ReadOnlyGameDirMixin, unittest.TestCase):
    """变体判定 vs 游戏自己的 `_Segment.variant_to_play`。

    这是**扩展口径**的地基：变体选对 ⇒ 场景名册才取对
    ⇒ 「单位后续登场几次」的扩展数字才对。

    ⚠️ 两套输入都验：
      * 存档里玩家**实际**持有的 token；
      * 「理论最大」token 集（未来所有场景的 token 全收）——
        这是 §27 口径③ 要用的输入。
    """

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏 ⇒ 无法取真值")
        cls.candidates = _candidate_saves()
        if not cls.candidates:
            raise unittest.SkipTest("本机没有真实存档")

    def _check_save(self, save_path: Path):
        from save_modifier_core.appearances import select_variant

        try:
            truth, state = _game_truth(save_path)
        except Exception:
            self.skipTest("游戏读不了这个存档")
        if not truth:
            self.skipTest("这个存档算不出真值")

        # 游戏自己的段对象（里面有 `_needed_tokens` 与 `_used_scenario_tokens`）
        tmpdir = tempfile.mkdtemp(prefix="uoc2_seg_")
        dst = os.path.join(tmpdir, save_path.name)
        shutil.copy2(str(save_path), dst)
        try:
            from uoc2.state.campaign.campaign import Campaign
            camp = Campaign.load(dst)
            doc = camp.campaign_doc

            import zipfile
            with zipfile.ZipFile(str(save_path)) as z:
                m = yaml.safe_load(z.read("main.yml").decode("utf-8")) or {}
            save_tokens = [tuple(t) for t in (m.get("tokens") or [])]

            # 理论最大 token 集：这个战役所有段的 required_tokens 全收
            max_tokens = set()
            for front_name in camp.in_state.fronts.keys():
                front = doc.get_front(front_name)
                if front is None:
                    continue
                for seg_name in sorted(front.segments.get_segment_names()):
                    seg = front.get_segment(seg_name)
                    if seg is None:
                        continue
                    for rt in (getattr(seg, "required_tokens", None) or []):
                        # 运行时是 SimpleNamespace，包里是 dict ⇒ 两种都支持
                        toks = (rt.get("tokens") if isinstance(rt, dict)
                                else getattr(rt, "tokens", None))
                        for pair in (toks or []):
                            max_tokens.add(tuple(pair))
            max_tokens = sorted(max_tokens)

            ok = tot = 0
            diffs = []
            for front_name in camp.in_state.fronts.keys():
                front = doc.get_front(front_name)
                if front is None:
                    continue
                for seg_name in sorted(front.segments.get_segment_names()):
                    seg = front.get_segment(seg_name)
                    if seg is None:
                        continue
                    needed = seg._needed_tokens
                    used = seg._used_scenario_tokens
                    for scen in sorted({s for (s, _v) in needed}):
                        for label, toks in (("存档", save_tokens),
                                            ("理论最大", max_tokens)):
                            g = seg.variant_to_play(scen, toks)
                            o = select_variant(needed, used, scen, toks)
                            tot += 1
                            if g == o:
                                ok += 1
                            else:
                                diffs.append((seg_name, scen, label, g, o))
            self.assertEqual(diffs, [],
                             "存档 %s：变体判定与游戏不一致 %d 处" %
                             (save_path.name, len(diffs)))
            if tot == 0:
                self.skipTest("该存档没有变体候选（各段均无需 token）")
            return tot
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_variant_selection_matches_game(self):
        """逐个存档对照（战役存档 + 历史存档各几个）。"""
        checked = 0
        for p in self.candidates[:12]:
            out = []
            try:
                with self.subTest(save=p.name):
                    out.append(self._check_save(p))
            except unittest.SkipTest:
                continue
            if out and out[0] > 0:
                checked += 1
        if checked == 0:
            self.skipTest("没有可对照的存档")


class _DictOnlySerialization:
    """只读序列化对象的**表示层**代理：强制 `ns=False`（返回 dict）。

    ⚠️ 游戏的 `SerializationDirectory.load_yaml` 默认 `ns=True` ⇒ 返回
    `types.SimpleNamespace`；而 `VariantSerialization.load_yaml` 内部用
    **`e['id']` 下标** ⇒ 不传 validation_schema 直接调会抛
    `TypeError: 'types.SimpleNamespace' object is not subscriptable`。
    实机路径不炸是因为调用方都传了 schema。
    本代理**只改返回值的表示**，合并语义仍由游戏自己的
    `VariantSerialization` 决定。
    """

    def __init__(self, inner):
        self._inner = inner

    def isfile(self, *path):
        return self._inner.isfile(*path)

    def subdirs(self, *path):
        return self._inner.subdirs(*path)

    def load_yaml(self, *path, **kw):
        kw["ns"] = False
        return self._inner.load_yaml(*path, **kw)

    def load_numpy(self, *path, **kw):
        return self._inner.load_numpy(*path, **kw)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _game_variant_roster(scen_dir: Path, variant: str) -> set:
    """游戏自己的 `VariantSerialization`（for_game=True）读三文件 ⇒ 单位 id。"""
    from _guard import read_only_dir
    from uoc2.state.scenario.variant_serialization import (
        VariantSerialization)

    base = _DictOnlySerialization(read_only_dir(str(scen_dir)))  # ⚠️ mode='r'
    vs = VariantSerialization(base, variant)

    def _g(obj, key):
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)

    out = set()
    for u in (vs.load_yaml("units.yml") or []):
        v = _g(u, "id")
        if v is not None:
            out.add(int(v))
    for e in (vs.load_yaml("enroute_units.yml") or []):
        uu = _g(e, "unit")
        if uu is not None:
            v = _g(uu, "id")
            if v is not None:
                out.add(int(v))
    for p in (vs.load_yaml("prepositioned_assets.yml") or []):
        uu = _g(p, "unit")
        if uu is not None:
            v = _g(uu, "id")
            if v is not None:
                out.add(int(v))
    return out


def _iter_game_variants():
    """游戏包里全部 (战役, 场景, 变体, 场景目录, 变体目录)。"""
    pkgs = GAME_DIR / "_packages"
    if not pkgs.is_dir():
        return
    for pkg in sorted(pkgs.iterdir()):
        cdir = pkg / "data" / "campaigns"
        if not cdir.is_dir():
            continue
        for camp in sorted(cdir.iterdir()):
            sroot = camp / "scenarios"
            if not sroot.is_dir():
                continue
            for scen in sorted(sroot.iterdir()):
                vroot = scen / "variants"
                if not vroot.is_dir():
                    continue
                for var in sorted(vroot.iterdir()):
                    if var.is_dir():
                        yield (camp.name, scen.name, var.name, scen, var)


class TestVariantRosterAgainstGame(ReadOnlyGameDirMixin, unittest.TestCase):
    """变体名册（三文件）必须与**游戏自己的 `VariantSerialization`** 一致。

    判据来源：`docs/证据脚本/e176_variant_three_files.py`
    （实测 108/108 一致；只看 `units.yml` 的旧口径 90/108 不一致）。
    """

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏")

    def test_package_variant_roster_matches_game(self):
        _setup_game()
        from save_modifier_core.appearances import variant_roster_unit_ids

        checked = 0
        for camp, scen, var, scen_dir, var_dir in _iter_game_variants():
            truth = _game_variant_roster(scen_dir, var)
            ours = variant_roster_unit_ids(scen_dir, var_dir)
            self.assertEqual(
                ours, truth,
                "变体名册与游戏不一致：%s/%s/%s  我们多=%s  游戏多=%s"
                % (camp, scen, var, sorted(ours - truth),
                   sorted(truth - ours)))
            checked += 1
        self.assertGreater(checked, 0, "游戏包里没找到任何变体")

    def test_save_variant_roster_matches_game(self):
        """存档里的变体名册（存档优先路径）与游戏真值一致。"""
        _setup_game()
        from save_modifier_core import open_save
        from save_modifier_core.appearances import variant_roster_ids_from_save
        from tests._helpers import save_root

        d = save_root() / "campaigns"
        if not d.is_dir():
            self.skipTest("没有战役存档目录")
        saves = [p for p in sorted(d.glob("*.usg"))
                 if "BACKUP" not in p.name]
        if not saves:
            self.skipTest("没有战役存档")

        # 变体目录索引：<战役>.usc/<场景>/<变体>
        index = {}
        for camp, scen, var, scen_dir, _var_dir in _iter_game_variants():
            index[(camp.replace(".usc", ""), scen, var)] = scen_dir

        checked = 0
        for p in saves:
            try:
                with open_save(str(p)) as save:
                    names = list(save.list_names())
                    campaign_id = (save.root_main() or {}).get("campaign_id")
                    prefix = "document/scenarios/"
                    seen = set()
                    for n in names:
                        if not n.startswith(prefix):
                            continue
                        parts = n[len(prefix):].split("/")
                        if len(parts) >= 4 and parts[1] == "variants":
                            seen.add((parts[0], parts[2]))
                    for scen, var in sorted(seen):
                        key = (str(campaign_id), scen, var)
                        if key not in index:
                            continue
                        truth = _game_variant_roster(index[key], var)
                        ours = variant_roster_ids_from_save(save, scen, var)
                        self.assertEqual(
                            ours, truth,
                            "存档 %s 的变体名册与游戏不一致：%s/%s  我们多=%s"
                            "  游戏多=%s"
                            % (p.name, scen, var, sorted(ours - truth),
                               sorted(truth - ours)))
                        checked += 1
            except AssertionError:
                raise
            except Exception:
                continue
        if checked == 0:
            self.skipTest("存档里没有可对照的变体")


class TestExtendedScope(unittest.TestCase):
    """扩展口径（分支 + 变体）——**游戏没有这个数字** ⇒ 自建不变量基准。

    ⚠️ 扩展口径（§27 口径③⑨⑩）= 按分支可达性走 + 变体精确匹配。
    游戏只算历史线 ⇒ **没有现成真值** ⇒ 用**不变量**做判据：

      I1 历史线有、扩展口径没有的场景，**必须**属于被免费分支顶替而跳过的段
         （`skipped_segments`）—— 顶替是游戏 `get_front_plans` 的真实行为
         （`campaign.py:497-499`），不是我们凭空少算；
      I2 变体**替换**名册 ⇒ 逐单位次数**可以变小**（不是缺陷：
         变体是另一个名册，实测 bocage 70 → 32 个单位）；
      I3 `skipped_segments` 每一项的字段必须完整（口径⑦ 要拿去标记）。
    """

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏")
        from tests._helpers import save_root
        d = save_root() / "campaigns"
        if not d.is_dir():
            raise unittest.SkipTest("没有战役存档目录")
        cls.saves = [p for p in sorted(d.glob("*.usg"))
                     if "BACKUP" not in p.name]

    def test_extended_scope_invariants(self):
        from save_modifier_core.appearances import (
            future_appearances, scenarios_from_segments,
            _save_front_segments, _front_segments, _find_campaign_dir)
        from save_modifier_core import open_save
        from save_modifier_core.paths import CorePaths

        if not self.saves:
            self.skipTest("没有战役存档")

        paths = CorePaths.discover()
        checked = 0
        for p in self.saves:
            try:
                with open_save(str(p)) as save:
                    base = future_appearances(save)
                    ext = future_appearances(save, include_branches=True,
                                             theoretical_tokens=True)
                    campaign_dir = _find_campaign_dir(
                        paths,
                        str((save.root_main() or {}).get("campaign_id") or ""))
                    # 被顶替的段各自带哪些场景
                    skipped_scenarios = set()
                    for sk in ext.skipped_segments:
                        front = str(sk["front"])
                        segs = _save_front_segments(save, front)
                        if not segs and campaign_dir is not None:
                            segs = _front_segments(campaign_dir, front)
                        for sc in scenarios_from_segments(
                                segs, [str(sk["segment"])]):
                            skipped_scenarios.add(sc)
            except Exception as exc:
                self.fail("存档 %s：扩展口径抛异常 %r" % (p.name, exc))

            # I1：历史线有、扩展没有的场景必须属于被顶替的段
            lost = set(base.scenarios) - set(ext.scenarios)
            self.assertTrue(
                lost <= skipped_scenarios,
                "存档 %s：扩展口径少了这些场景，但它们不属于任何被顶替的段："
                "%s（被顶替段的场景=%s）"
                % (p.name, sorted(lost), sorted(skipped_scenarios)))

            # I3：skipped_segments 字段完整（口径⑦ 要拿去标记）
            for sk in ext.skipped_segments:
                for key in ("conference", "segment", "replaced_by", "tokens",
                            "cost", "front"):
                    self.assertIn(key, sk,
                                  "存档 %s：skipped_segments 缺字段 %s"
                                  % (p.name, key))
                self.assertTrue(str(sk["segment"]),
                                "存档 %s：被顶替的段名是空的" % p.name)
                self.assertTrue(str(sk["replaced_by"]),
                                "存档 %s：顶替者段名是空的" % p.name)
                self.assertEqual(sk["cost"], 0,
                                 "存档 %s：只有免费分支才顶替主线" % p.name)

            # 扩展口径本身不能为空（否则说明扩展没生效）
            self.assertTrue(ext.scenarios,
                            "存档 %s：扩展口径没有未来场景" % p.name)
            checked += 1
        self.assertGreater(checked, 0, "没有可检查的存档")

    def test_branch_changes_the_scenario_set(self):
        """有分支的战役 ⇒ 扩展口径的场景集合**与历史线不同**。

        ⚠️ 2026-12-06 改：旧判据是「场景数更多」，但免费分支有 token 时会
        **顶替**主线（`get_front_plans`）⇒ 扩展口径可以**更少**。
        现在只要求「集合不同」，并说明差异来自分支或被顶替的段。
        """
        from save_modifier_core.appearances import future_appearances
        from save_modifier_core import open_save

        found = False
        for p in self.saves:
            try:
                with open_save(str(p)) as save:
                    base = future_appearances(save)
                    ext = future_appearances(save, include_branches=True)
            except Exception:
                continue
            if set(ext.scenarios) != set(base.scenarios) or \
                    ext.skipped_segments:
                found = True
                break
        if not found:
            self.skipTest("本机存档里没有走到分支的战役（无法验证分支生效）")


class TestRouteGraph(ReadOnlyGameDirMixin, unittest.TestCase):
    """路线路图（玩家指定路线）—— 真实存档上的不变量。

    判据（没有游戏真值：游戏只算历史线）：
      R1 路线 = 历史线时，统计必须与历史线**逐单位一致**（`routes` 只是换链）；
      R2 图上的**每个终点**都必须能倒推出完整路线（分叉处给选择即可）；
      R3 历史线的段必须**都在图上**（图不能漏掉主线）；
      R4 不可选的边必须带**原因**（`token` / `segment` / `not_offered`）；
      R5 选了分支的路线 ⇒ `skipped_segments` 必须标出那场会议**没走**的主线段。
    """

    @classmethod
    def setUpClass(cls):
        if not (GAME_DIR / "lib" / "uoc2").is_dir():
            raise unittest.SkipTest("本机没装游戏")
        from tests._helpers import save_root
        d = save_root() / "campaigns"
        if not d.is_dir():
            raise unittest.SkipTest("没有战役存档目录")
        cls.saves = [p for p in sorted(d.glob("*.usg"))
                     if "BACKUP" not in p.name]

    @staticmethod
    def _resolve(graph, target):
        """倒推到走通（遇分叉选第一个候选）；返回路线或 None。"""
        from save_modifier_core.routes import route_to
        choices = {}
        r = route_to(graph, target, choices=choices)
        guard = 0
        while not r["complete"] and r["pending"] and guard < 12:
            choices[r["pending"]["key"]] = r["pending"]["candidates"][0]["from"]
            r = route_to(graph, target, choices=choices)
            guard += 1
        return r if r["complete"] else None

    def _each_front(self):
        """逐存档逐战线产出 `(save, front, graph, tracks, start)`。"""
        from save_modifier_core import open_save
        from save_modifier_core.paths import CorePaths
        from save_modifier_core.routes import front_route_graphs
        import save_modifier_core.appearances as ap

        paths = CorePaths.discover()
        for p in self.saves:
            try:
                with open_save(str(p)) as save:
                    graphs = front_route_graphs(save, paths=paths)
                    main = save.root_main() or {}
                    cid = str(main.get("campaign_id") or "")
                    cdir = ap._find_campaign_dir(paths, cid)
                    fronts = (main.get("in_state") or {}).get("fronts") or {}
                    for front, g in graphs.items():
                        tracks = (ap._save_front_tracks(save, front)
                                  or ap._front_tracks(cdir, front))
                        fd = fronts.get(front) or {}
                        played = fd.get("played_segments") or []
                        cur = fd.get("segment") or None
                        start = (str(played[-1]) if played
                                 else (str(cur) if cur else None))
                        yield p, save, front, g, tracks, start
            except Exception:
                continue

    def test_default_route_matches_history(self):
        """R1：路线 = 历史线 ⇒ 统计与历史线逐单位一致。"""
        from save_modifier_core.appearances import (future_appearances,
                                                   segment_chain)
        checked = 0
        for p, save, front, g, tracks, start in self._each_front():
            chain = segment_chain(tracks, start_segment=start)
            base = future_appearances(save)
            routed = future_appearances(save, routes={front: chain})
            self.assertEqual(routed.counts, base.counts,
                             "%s/%s：路线=历史线时统计变了" % (p.name, front))
            self.assertEqual(list(routed.scenarios), list(base.scenarios))
            self.assertEqual(routed.skipped_segments, ())
            checked += 1
        if checked == 0:
            self.skipTest("没有可检查的存档/战线")

    def test_every_endpoint_resolves(self):
        """R2：每个终点都能倒推出完整路线。"""
        from save_modifier_core.routes import route_to
        checked = 0
        for p, save, front, g, tracks, start in self._each_front():
            for node in g["nodes"]:
                if node == g["start"]:
                    continue
                r = self._resolve(g, node)
                self.assertIsNotNone(
                    r, "%s/%s：终点 %s 走不通" % (p.name, front, node))
                if g["start"] is None:
                    # 起点为空（战役/战线刚开始）⇒ 路线从第一场会议起
                    self.assertIn(
                        r["route"][0],
                        {e["to"] for e in g["edges"] if e["from"] is None},
                        "%s/%s：终点 %s 的路线没从第一场会议开始"
                        % (p.name, front, node))
                else:
                    self.assertEqual(r["route"][0], g["start"])
                self.assertEqual(r["route"][-1], node)
                # 路线上的边必须会议序号连续
                idx = [e["conf_index"] for e in r["edges"]]
                self.assertEqual(idx, list(range(idx[0], idx[0] + len(idx))))
                checked += 1
        if checked == 0:
            self.skipTest("没有可检查的存档/战线")
        _ = route_to

    def test_history_chain_is_on_the_graph(self):
        """R3：历史线的段都在图上。"""
        from save_modifier_core.appearances import segment_chain
        for p, save, front, g, tracks, start in self._each_front():
            chain = segment_chain(tracks, start_segment=start)
            for seg in chain:
                self.assertIn(seg, g["nodes"],
                              "%s/%s：历史线段 %s 不在图上"
                              % (p.name, front, seg))

    def test_blocked_edges_carry_a_reason(self):
        """R4：不可选的边必须带原因。"""
        from save_modifier_core.routes import (REASON_NOT_OFFERED,
                                               REASON_SEGMENT, REASON_TOKEN)
        allowed = {REASON_TOKEN, REASON_SEGMENT, REASON_NOT_OFFERED}
        seen = set()
        for p, save, front, g, tracks, start in self._each_front():
            for e in g["edges"]:
                if e["available"]:
                    self.assertIsNone(e["reason"])
                    continue
                self.assertIn(e["reason"], allowed,
                              "%s/%s：边 %s→%s 的原因 %r 不认识"
                              % (p.name, front, e["from"], e["to"],
                                 e["reason"]))
                seen.add(e["reason"])
        _ = seen

    def test_branch_route_marks_the_skipped_default(self):
        """R5：选了分支 ⇒ 那场会议的主线段记进 `skipped_segments`。"""
        from save_modifier_core.appearances import future_appearances
        found = 0
        for p, save, front, g, tracks, start in self._each_front():
            # 找一条**只能经分支**到达的终点
            default_targets = {e["to"] for e in g["edges"]
                               if e["kind"] == "default"}
            branch_only = [n for n in g["nodes"]
                           if n not in default_targets and n != g["start"]]
            for node in branch_only:
                r = self._resolve(g, node)
                if r is None:
                    continue
                branch_edges = [e for e in r["edges"] if e["kind"] != "default"]
                if not branch_edges:
                    continue
                rep = future_appearances(save, routes={front: r})
                marked = {str(x["replaced_by"]) for x in rep.skipped_segments}
                for e in branch_edges:
                    self.assertIn(str(e["to"]), marked,
                                  "%s/%s：选了分支 %s 却没标记跳关"
                                  % (p.name, front, e["to"]))
                found += 1
                break
        if found == 0:
            self.skipTest("本机存档里没有只能经分支到达的终点")


if __name__ == "__main__":
    unittest.main()
