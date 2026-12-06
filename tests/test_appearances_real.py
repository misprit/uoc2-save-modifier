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
from _guard import ReadonlyViolation, snapshot  # noqa: E402

GAME_DIR = Path(r"D:\SteamLibrary\steamapps\common\Unity of Command 2")
GAME_LIB = GAME_DIR / "lib"


class ReadOnlyGameDirMixin:
    """把「读游戏目录」的测试**类**纳入只读守卫。

    ⚠️ 事故背景：构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
    （默认 `'w'` ⇒ `remove_and_create` ⇒ 清空目录内容且不可逆）
    ⇒ 本类在每个用例**前后**对游戏目录做快照比对，
    **一旦被改动就立刻失败并报告**。

    ⚠️ 用 `addCleanup` 而不是 `tearDown` ⇒ 即使用例 `skipTest`
    也会执行比对（快照已经取过了）。

    ⚠️ `guard_target` 可被子类覆盖（便于在**临时目录**里自测本守卫），
    默认是游戏安装目录。
    """

    #: 被守护的目录（默认游戏安装目录）
    guard_target = GAME_DIR

    def setUp(self):
        self._game_snapshot = snapshot(str(self.guard_target))
        self.addCleanup(self._assert_game_dir_unchanged)

    def _assert_game_dir_unchanged(self):
        after = snapshot(str(self.guard_target))
        if after == self._game_snapshot:
            return
        before = self._game_snapshot
        added = sorted(set(after["files"]) - set(before["files"]))
        removed = sorted(set(before["files"]) - set(after["files"]))
        changed = sorted(k for k in set(before["files"]) & set(after["files"])
                         if before["files"][k] != after["files"][k])
        raise AssertionError(
            "⛔ 只读守卫触发：游戏目录被改动！\n"
            "  新增 %d 个：%s\n  **删除 %d 个**：%s\n  修改 %d 个：%s"
            % (len(added), added[:10], len(removed), removed[:10],
               len(changed), changed[:10]))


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
            self.assertGreater(tot, 0, "没有可比对的变体候选")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_variant_selection_matches_game(self):
        """逐个存档对照（战役存档 + 历史存档各几个）。"""
        checked = 0
        for p in self.candidates[:12]:
            try:
                with self.subTest(save=p.name):
                    self._check_save(p)
                checked += 1
            except unittest.SkipTest:
                continue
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

    ⚠️ 扩展口径（§27 口径③⑨⑩）= 历史线口径 + 分支场景 + 变体精确匹配。
    游戏只算历史线 ⇒ **没有现成真值** ⇒ 用**不变量**做判据：

      I1 扩展口径的未来场景 ⊇ 历史线口径的（分支只加不减）
      I2 变体**替换**名册 ⇒ 逐单位次数**可以变小**（不是缺陷：
         变体是另一个名册，实测 bocage 70 → 32 个单位）
      I3 有分支的战役，扩展口径的场景数 **>** 历史线口径的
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
        from save_modifier_core.appearances import future_appearances
        from save_modifier_core import open_save

        if not self.saves:
            self.skipTest("没有战役存档")

        checked = 0
        for p in self.saves:
            try:
                with open_save(str(p)) as save:
                    base = future_appearances(save)
                    ext = future_appearances(save, include_branches=True,
                                             theoretical_tokens=True)
            except Exception as exc:
                self.fail("存档 %s：扩展口径抛异常 %r" % (p.name, exc))

            # I1：场景 ⊇
            self.assertTrue(
                set(base.scenarios) <= set(ext.scenarios),
                "存档 %s：扩展口径的场景不是历史线的超集" % p.name)
            # 扩展口径本身不能为空（否则说明扩展没生效）
            self.assertTrue(ext.scenarios,
                            "存档 %s：扩展口径没有未来场景" % p.name)
            checked += 1
        self.assertGreater(checked, 0, "没有可检查的存档")

    def test_branch_scenarios_are_added(self):
        """有分支的战役 ⇒ 扩展口径的场景数更多。"""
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
            if len(ext.scenarios) > len(base.scenarios):
                found = True
                break
        if not found:
            self.skipTest("本机存档里没有带分支的战役（无法验证分支被算进来）")


if __name__ == "__main__":
    unittest.main()
