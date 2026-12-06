# -*- coding: utf-8 -*-
"""
⚠️ **只读守卫**（2026-12-06 事故后新增）
   本脚本读**游戏安装目录** ⇒ 跑前跑后对游戏目录做**快照比对**
   （文件数 + 总大小 + mtime），不一致**立刻中止并报告**。
   背景：本项目曾因构造游戏的 `SerializationDirectory(...)` 没传 `mode='r'`
   （默认 `'w'` ⇒ 清空目录内容）而**永久删除**了 `west.usc` 的内容。
   ⇒ 本脚本构造序列化对象**一律走 `_guard.read_only_dir()`**（强制 `mode='r'`）。

E176: 变体场景名册到底怎么算 —— 三文件（units / enroute_units / prepositioned_assets）

取证目标
--------
步骤 2 留下的缺口：`variant_roster_ids_from_save()` 只合并了 `units.yml`。
变体场景在**游戏里实际**的单位集合到底由哪些文件决定、怎么合并？

字节码已读到的规则（`variant_serialization.pyc` / `scenario_data_validation.pyc`）：
  * `variant_deleted_attrs = ('units','hqs','stragglers','supply_sources',
     'supply_hubs','objectives','pp_assets')`
  * `_entity_filenames = {attr + '.yml': attr}` + 显式
    `_entity_filenames['prepositioned_assets.yml'] = 'pp_assets'`
    ⇒ **`enroute_units.yml` 不在表里**；
  * `VariantSerialization.load_yaml(filename)`：
      - `filename in _entity_filenames`：
          var = 变体目录里该文件（没有 ⇒ 空列表）
          if for_game and 基础有该文件:
              deleted = set(deleted_entities.get(ent_attr, []))
              deleted.update(e['id'] for e in var)          # ⚠️ 变体自己的 id 也进 deleted
              var.extend(e for e in 基础该文件 if e['id'] not in deleted)
          return var
      - 否则（**enroute_units.yml 走这里**）：
          变体目录有该文件 ⇒ 只返回变体那份；没有 ⇒ **None（基础的也不继承）**
  * 实机路径：`Game.new`（`game.pyc:191-192`）在变体存在时用
    `VariantSerialization(serialization, variant)`（`for_game` 默认 True）
    ⇒ `Gamelike._load_entities` 从**这个** serialization 读
    `UnitState.FILENAME` / `PrepositionedAssetState.FILENAME` / `enroute_units.yml`。

本脚本做的事
------------
对**每个战役包的每个变体**：
  * 用**游戏自己的** `VariantSerialization`（for_game=True）读三文件 ⇒ 真值 id 集；
  * 用两个纯 YAML 复算对照：
      A = 现行实现口径（只 units.yml，且把 deleted 同时从变体和基础里扣掉）
      B = 按字节码的三文件口径
  * 报告不一致处 + 数据事实（变体目录有哪些文件、deleted_entities 用了哪些键、
    有没有「变体 id 同时出现在 deleted 里」的条目、pp_assets 条目有没有顶层 id）。

只读：不写游戏目录、不写玩家存档。
"""
import io
import os
import sys
import traceback
from collections import Counter

import yaml

# ---- 只读守卫（2026-12-06 事故后新增）：任何涉及游戏目录的读都必须经过它 ----
_sys = sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _guard import guard_readonly, read_only_dir  # noqa: E402


GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")
PKGS = os.path.join(GAME, "_packages")
OUT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "..", ".scratch", "e176_out.txt")
OUT = None


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def load(p):
    if not os.path.isfile(p):
        return None
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return yaml.safe_load(f.read())


def entries(p):
    """读一个 yml 列表文件 ⇒ dict 列表（坏条目跳过）。"""
    raw = load(p)
    if not isinstance(raw, list):
        return []
    return [x for x in raw if isinstance(x, dict)]


# ------------------------------------------------------------------ 游戏侧

def setup_game():
    sys.dont_write_bytecode = True
    sys.frozen = True
    sys.executable = os.path.join(GAME, "uoc2.exe")
    for d in (GAME, GAME_LIB, os.path.join(GAME, "bin", "win64")):
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
    sys.path.insert(0, GAME_LIB)

    from uoc2.globals import app
    from uoc2.paths import init_paths
    from uoc2.settings import init_settings
    from uoc2.constants import init_constants

    app.paths = init_paths()
    app.paths.init_packages()
    gp = app.paths._game_package_dir
    if os.path.isdir(gp):
        for name in sorted(os.listdir(gp)):
            p = os.path.join(gp, name)
            if os.path.isdir(p) and name not in app.paths._packages:
                app.paths._packages.append(p)
    user_dir = os.path.dirname(app.paths.settings_file)
    app.settings, app.settings_rw = init_settings(user_dir)
    app.constants = init_constants()
    return app


def _get(obj, key):
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _ids_from(units, enroute, ppa):
    out = set()
    for u in (units or []):
        v = _get(u, "id")
        if v is not None:
            out.add(int(v))
    for e in (enroute or []):
        uu = _get(e, "unit")
        if uu is not None:
            v = _get(uu, "id")
            if v is not None:
                out.add(int(v))
    for p in (ppa or []):
        uu = _get(p, "unit")
        if uu is not None:
            v = _get(uu, "id")
            if v is not None:
                out.add(int(v))
    return out


class _DictOnlyDir:
    """只读序列化对象的**表示层**代理：强制 `ns=False`（返回 dict）。

    ⚠️ 为什么需要它（实测）：
      游戏的 `SerializationDirectory.load_yaml` 默认 `ns=True` ⇒ 返回
      `types.SimpleNamespace`；而 `VariantSerialization.load_yaml` 内部用
      **`e['id']` 下标**（`variant_serialization.py:52-55`）⇒ 直接调
      `VariantSerialization.load_yaml('units.yml')`（不传 schema）会抛
      `TypeError: 'types.SimpleNamespace' object is not subscriptable`。
      实机路径之所以不炸，是因为调用方**都传了 validation_schema**。
      本代理**只改返回值的表示（namespace → dict）**，不改任何合并语义
      ⇒ 仍由游戏自己的 `VariantSerialization` 决定「读哪些文件、怎么合并」。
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


def game_truth(scen_dir, variant):
    """游戏自己的 VariantSerialization（for_game=True）读三文件。"""
    from uoc2.state.scenario.variant_serialization import VariantSerialization
    base = _DictOnlyDir(read_only_dir(scen_dir))       # ⚠️ 强制 mode='r'
    vs = VariantSerialization(base, variant)          # for_game 默认 True
    units = vs.load_yaml("units.yml") or []
    enroute = vs.load_yaml("enroute_units.yml") or []
    ppa = vs.load_yaml("prepositioned_assets.yml") or []
    return _ids_from(units, enroute, ppa)


def game_base(scen_dir):
    base = _DictOnlyDir(read_only_dir(scen_dir))
    units = base.load_yaml("units.yml") or []
    enroute = base.load_yaml("enroute_units.yml") or []
    ppa = base.load_yaml("prepositioned_assets.yml") or []
    return _ids_from(units, enroute, ppa)


# ------------------------------------------------------------------ 我们侧

def ours_A(base_dir, var_dir):
    """现行实现口径：只 units.yml，deleted 同时从变体和基础扣。"""
    deleted = load(os.path.join(var_dir, "deleted_entities.yml")) or {}
    del_units = set()
    for x in (deleted.get("units") or []):
        try:
            del_units.add(int(x))
        except (TypeError, ValueError):
            pass
    var_ids = {int(e["id"]) for e in entries(os.path.join(var_dir, "units.yml"))
               if e.get("id") is not None}
    var_ids -= del_units
    base_ids = {int(e["id"]) for e in entries(os.path.join(base_dir, "units.yml"))
                if e.get("id") is not None}
    base_ids -= del_units
    return var_ids | (base_ids - var_ids)


def _merged(var_entries, base_entries, deleted_ids):
    """字节码口径：变体条目原样保留；基础里 id 不在 (deleted ∪ 变体 id) 的补进来。"""
    var_ids = {int(e["id"]) for e in var_entries if e.get("id") is not None}
    out = list(var_entries)
    blocked = set(deleted_ids) | var_ids
    for e in base_entries:
        v = e.get("id")
        if v is None:
            continue
        if int(v) not in blocked:
            out.append(e)
    return out


def ours_B(base_dir, var_dir):
    """按字节码的三文件口径。"""
    deleted = load(os.path.join(var_dir, "deleted_entities.yml")) or {}

    def _del(key):
        s = set()
        for x in (deleted.get(key) or []):
            try:
                s.add(int(x))
            except (TypeError, ValueError):
                pass
        return s

    units = _merged(entries(os.path.join(var_dir, "units.yml")),
                    entries(os.path.join(base_dir, "units.yml")),
                    _del("units"))
    # ⚠️ enroute_units.yml 不在 _entity_filenames ⇒ 只看变体目录，基础的**不继承**
    enroute = entries(os.path.join(var_dir, "enroute_units.yml"))
    ppa = _merged(entries(os.path.join(var_dir, "prepositioned_assets.yml")),
                  entries(os.path.join(base_dir, "prepositioned_assets.yml")),
                  _del("pp_assets"))
    return _ids_from(units, enroute, ppa)


# ------------------------------------------------------------------ 主流程

def iter_variants():
    for pkg in sorted(os.listdir(PKGS)):
        cdir = os.path.join(PKGS, pkg, "data", "campaigns")
        if not os.path.isdir(cdir):
            continue
        for camp in sorted(os.listdir(cdir)):
            sroot = os.path.join(cdir, camp, "scenarios")
            if not os.path.isdir(sroot):
                continue
            for scen in sorted(os.listdir(sroot)):
                vroot = os.path.join(sroot, scen, "variants")
                if not os.path.isdir(vroot):
                    continue
                for var in sorted(os.listdir(vroot)):
                    vdir = os.path.join(vroot, var)
                    if os.path.isdir(vdir):
                        yield (pkg, camp, scen, var,
                               os.path.join(sroot, scen), vdir)


def _main_inner():
    setup_game()
    P("=" * 78)
    P("E176 变体名册三文件取证")
    P("=" * 78)

    file_counter = Counter()
    delkey_counter = Counter()
    n = 0
    bad_A = []
    bad_B = []
    both_files = 0
    var_in_deleted = 0
    ppa_no_top_id = 0
    base_mismatch = []

    for pkg, camp, scen, var, sdir, vdir in iter_variants():
        n += 1
        for fn in sorted(os.listdir(vdir)):
            file_counter[fn] += 1
        deleted = load(os.path.join(vdir, "deleted_entities.yml")) or {}
        for k in deleted:
            delkey_counter[k] += 1

        # 数据事实：变体 id 同时出现在 deleted 里？
        del_units = set()
        for x in (deleted.get("units") or []):
            try:
                del_units.add(int(x))
            except (TypeError, ValueError):
                pass
        var_unit_ids = {int(e["id"])
                        for e in entries(os.path.join(vdir, "units.yml"))
                        if e.get("id") is not None}
        if var_unit_ids & del_units:
            var_in_deleted += 1
            P("  [事实] 变体 id 同时在 deleted_units 里：%s/%s/%s 交集=%s"
              % (camp, scen, var, sorted(var_unit_ids & del_units)))

        # 数据事实：pp_assets 条目有没有顶层 id？
        for e in entries(os.path.join(vdir, "prepositioned_assets.yml")):
            if e.get("id") is None:
                ppa_no_top_id += 1

        if (os.path.isfile(os.path.join(vdir, "enroute_units.yml"))
                and os.path.isfile(os.path.join(sdir, "enroute_units.yml"))):
            both_files += 1

        try:
            truth = game_truth(sdir, var)
        except Exception as exc:
            P("  [异常] 游戏侧读取失败 %s/%s/%s: %r" % (camp, scen, var, exc))
            P(traceback.format_exc())
            continue

        a = ours_A(sdir, vdir)
        b = ours_B(sdir, vdir)
        if a != truth:
            bad_A.append((camp, scen, var, sorted(truth - a), sorted(a - truth)))
        if b != truth:
            bad_B.append((camp, scen, var, sorted(truth - b), sorted(b - truth)))

        # 顺带核对基础名册（无变体）—— 确认我们读三文件的口径没跑偏
        try:
            gbase = game_base(sdir)
        except Exception as exc:
            P("  [异常] 基础读取失败 %s/%s: %r" % (camp, scen, exc))
            continue
        obase = _ids_from(entries(os.path.join(sdir, "units.yml")),
                          entries(os.path.join(sdir, "enroute_units.yml")),
                          entries(os.path.join(sdir, "prepositioned_assets.yml")))
        if gbase != obase:
            base_mismatch.append((camp, scen, sorted(gbase - obase),
                                  sorted(obase - gbase)))

    P("")
    P("变体总数: %d" % n)
    P("变体目录里出现的文件: %s" % dict(file_counter))
    P("deleted_entities 用到的键: %s" % dict(delkey_counter))
    P("变体与基础**都有** enroute_units.yml 的变体数: %d" % both_files)
    P("变体 units id 同时在 deleted_units 里的变体数: %d" % var_in_deleted)
    P("变体 pp_assets 条目缺顶层 id 的条数: %d" % ppa_no_top_id)
    P("")
    P("基础名册（无变体）三文件口径不一致的场景数: %d" % len(base_mismatch))
    for row in base_mismatch[:10]:
        P("   %s" % (row,))
    P("")
    P("A（现行实现：只 units.yml）不一致的变体数: %d / %d" % (len(bad_A), n))
    for row in bad_A[:15]:
        P("   %s/%s/%s  真值多=%s  我们多=%s" % row)
    P("")
    P("B（字节码三文件口径）不一致的变体数: %d / %d" % (len(bad_B), n))
    for row in bad_B[:15]:
        P("   %s/%s/%s  真值多=%s  我们多=%s" % row)
    P("")
    P("结论：%s" % ("B 与游戏真值完全一致" if not bad_B and n else "B 仍有不一致"))
    return 0 if (not bad_B and n) else 1


def main():
    global OUT
    OUT = io.open(OUT_PATH, "w", encoding="utf-8", newline="")
    try:
        return guard_readonly([GAME], _main_inner)
    finally:
        OUT.close()


if __name__ == "__main__":
    rc = main()
    print("EXIT=%d  输出=%s" % (rc, os.path.abspath(OUT_PATH)))
    sys.exit(rc)
