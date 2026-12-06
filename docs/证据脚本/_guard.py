# -*- coding: utf-8 -*-
"""证据脚本的**只读守卫**（2026-12-06 事故后新增）。

事故背景
--------
本项目曾因在**游戏安装目录**里构造游戏自己的
`SerializationDirectory(...)` 而**永久删除**了 `west.usc` 的整棵子树内容：
该类默认 `mode='w'` ⇒ `remove_and_create(location, create=True)`
⇒ win32 分支 `os.renames(dir, dir+'_')` + `shutil.rmtree(dir_)` + `makedirs`
⇒ **旧内容被永久删除（不过回收站），只留下一个空的目录骨架**。
⇒ **构造这个对象本身就等于清空目录**，而且不可逆。

实测（临时目录里复现）：`SerializationDirectory(v)` 之后
目录**仍然存在但内容为空** ⇒ 这正是 `west.usc` 事故后的现场形态
（只剩 `scenarios/bocage/` 空壳）。

本模块提供三道防线
----------------
1. `read_only_dir(path)` / `read_only_subdir(obj, path)`
   —— 构造游戏的序列化对象时**强制显式 `mode='r'`**，
   不依赖默认值（默认就是事故的根因）。
2. `snapshot(path)` —— 对目录做**快照**（文件数 + 总大小 +
   每个文件的 `(mtime, size)`）。
   ⚠️ **必须比大小**：实测「刚建的文件立刻覆写」有 188/200 的概率落在
   同一个时钟 tick 内 ⇒ mtime 不变，只比 mtime 会漏检。
3. `guard_readonly(paths, fn)` —— 跑前跑后比对快照，
   **不一致立刻抛异常并报告**（说明探针改动了它声称只读的东西）。

用法
----
```python
from _guard import guard_readonly, read_only_dir, snapshot

with guard_readonly([GAME_DIR], lambda: do_the_probe()):
    ...
```
"""
from __future__ import annotations

import os
import sys
from typing import Callable, Iterable


# ---------------------------------------------------------------- 快照

def snapshot(path: str) -> dict:
    """对目录做快照：文件数 / 总大小 / `(相对路径, (mtime, size))` 集合。

    ⚠️ 目录不存在时返回空快照（**不报错**）——
       调用方可以据此判断「目标本来就不在」。
    """
    path = os.path.abspath(path)
    files: dict[str, tuple[float, int]] = {}
    total = 0
    if os.path.isdir(path):
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames.sort()
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, path)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                files[rel] = (st.st_mtime, st.st_size)
                total += st.st_size
    return {"path": path, "exists": os.path.isdir(path),
            "count": len(files), "size": total, "files": files}


def _mtime_of(v):
    """快照值里的 mtime（兼容旧的裸 float 与新的 `(mtime, size)`）。"""
    return v[0] if isinstance(v, tuple) else v


def diff_snapshots(before: dict, after: dict) -> list[str]:
    """两份快照的差异描述（空列表 = 没变）。

    ⚠️ 同时比对 **mtime 与大小**；`mtime` 未变但大小变了也报「改写」。
    """
    out: list[str] = []
    bf, af = before.get("files", {}), after.get("files", {})
    if before.get("exists") != after.get("exists"):
        out.append("目录存在性变了：%s → %s" % (before.get("exists"),
                                              after.get("exists")))
    added = sorted(set(af) - set(bf))
    removed = sorted(set(bf) - set(af))
    common = set(bf) & set(af)
    changed = sorted(k for k in common if bf[k] != af[k])
    # 「mtime 未变但大小变了」单独报：这是同 tick 内改写的特征
    size_only = sorted(k for k in changed
                       if _mtime_of(bf[k]) == _mtime_of(af[k]))
    mtime_only = [k for k in changed if k not in set(size_only)]
    if added:
        out.append("新增 %d 个：%s" % (len(added), added[:10]))
    if removed:
        out.append("**删除 %d 个**：%s" % (len(removed), removed[:10]))
    if mtime_only:
        out.append("修改 %d 个：%s" % (len(mtime_only), mtime_only[:10]))
    if size_only:
        out.append("改写 %d 个（**mtime 未变但大小变了**）：%s"
                   % (len(size_only), size_only[:10]))
    return out


# ---------------------------------------------------------------- 守卫

class ReadonlyViolation(RuntimeError):
    """探针改动了它声称只读的目录。"""


def guard_readonly(paths: Iterable[str], fn: Callable[[], object]):
    """跑 `fn()`，前后对 `paths` 做快照比对；不一致**立刻抛异常**。

    ⚠️ 快照只比对**文件集合与 mtime** ⇒ 能发现删除/新增/改写；
       对「删除后按相同内容重建」这种 mtime 也变的情况同样能发现。
    """
    paths = [os.path.abspath(p) for p in paths]
    before = {p: snapshot(p) for p in paths}
    result = fn()
    after = {p: snapshot(p) for p in paths}
    problems: list[str] = []
    for p in paths:
        d = diff_snapshots(before[p], after[p])
        if d:
            problems.append("路径 %s 被改动：%s" % (p, "；".join(d)))
    if problems:
        raise ReadonlyViolation(
            "只读守卫触发（探针改动了它声称只读的目录）：\n  "
            + "\n  ".join(problems))
    return result


# ---------------------------------------------------------------- 游戏序列化

def read_only_dir(location: str):
    """构造游戏的 `SerializationDirectory`，**强制 `mode='r'`**。

    ⚠️ 默认 `mode='w'` 会 **删除并重建目录**（事故根因）⇒ 这里永不省略。
    """
    from tools.serialization import SerializationDirectory
    return SerializationDirectory(location, "r")


def read_only_subdir(obj, path):
    """构造游戏的 `SerializationSubdir`（**只包一层路径**，无 mode 参数）。"""
    from tools.serialization import SerializationSubdir
    return SerializationSubdir(obj, path)


def assert_ro_mode(ser) -> None:
    """断言一个序列化对象**不是**写模式。

    ⚠️⚠️ **实测结论：游戏的 `SerializationDirectory.__init__` 不保存 `mode`
    属性**（只有 `location`）⇒ **事后根本查不出**它是不是写模式
    ⇒ 任何「构造完再检查」的守卫都是**无效的**。

    ⇒ 唯一可靠的防线是**构造时强制传 `'r'`**（见 `read_only_dir` /
    `ReadOnlySerializationDir`）。本函数仅在对象**带 `mode` 属性**时有用
    （自定义的子类可能保留它），否则直接放行。
    """
    mode = getattr(ser, "mode", None)
    if mode is None:
        inner = getattr(ser, "obj", None)
        mode = getattr(inner, "mode", None)
    if mode is not None and mode != "r":
        raise ReadonlyViolation(
            "序列化对象的 mode=%r 不是只读 —— 会清空目录！" % (mode,))


class ReadOnlySerializationDir:
    """`SerializationDirectory` 的**只读包装**。

    ⚠️ 游戏的 `SerializationDirectory.__init__` **不保存 `mode`** ⇒ 事后查不出
    它是不是写模式 ⇒ 只能靠「构造时强制传 'r'」。本包装类把这个约束固化下来，
    避免有人图省事直接用原类。
    """

    __slots__ = ("_ser",)

    def __init__(self, location: str):
        self._ser = read_only_dir(location)

    def __getattr__(self, name):
        return getattr(self._ser, name)

    def __repr__(self):
        return "<ReadOnlySerializationDir %r>" % (getattr(self._ser,
                                                          "location", None),)


# ---------------------------------------------------------------- 自检

def _self_test() -> int:
    """自检：确认「默认 mode 会删目录」这个前提在本机依然成立，
    并确认本模块的只读构造**不会**删东西。

    ⚠️ 自检**只在临时目录**里做，绝不碰游戏目录。
    """
    import shutil
    import tempfile

    from tools.serialization import SerializationDirectory

    tmp = tempfile.mkdtemp(prefix="uoc2_guard_")
    try:
        # 1) 默认 mode 会**清空内容**（用**临时目录**验证，不碰游戏目录）
        #    实测形态：目录还在、内容没了（与 west.usc 事故现场一致）
        victim = os.path.join(tmp, "victim")
        os.makedirs(victim)
        keep = os.path.join(victim, "keep.txt")
        with open(keep, "w", encoding="utf-8") as f:
            f.write("hello")
        SerializationDirectory(victim)              # 默认 mode='w'
        emptied = (os.path.isdir(victim)
                   and not os.path.exists(keep))
        print("默认 mode 是否清空目录内容: %s（期望 True）" % emptied)

        # 2) 本模块的只读构造不会删
        victim2 = os.path.join(tmp, "victim2")
        os.makedirs(victim2)
        with open(os.path.join(victim2, "keep.txt"), "w", encoding="utf-8") as f:
            f.write("hello")
        read_only_dir(victim2)
        kept = os.path.exists(os.path.join(victim2, "keep.txt"))
        print("显式 mode='r' 是否保留: %s（期望 True）" % kept)

        # 3) 守卫能发现改动
        caught = False
        try:
            guard_readonly([tmp], lambda: shutil.rmtree(victim2))
        except ReadonlyViolation:
            caught = True
        print("守卫能否发现删除: %s（期望 True）" % caught)

        # 4) 写模式的 SerializationDirectory **事后查不出 mode**
        #    ⇒ 证明「构造时强制 'r'」是唯一可靠防线
        probe = SerializationDirectory(os.path.join(tmp, "x"), "w")
        detectable = getattr(probe, "mode", None) is not None
        print("写模式对象能否事后查出 mode: %s（期望 False ⇒ 只能构造时强制）"
              % detectable)

        return 0 if (emptied and kept and caught and not detectable) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(_self_test())
