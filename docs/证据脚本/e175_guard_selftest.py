# -*- coding: utf-8 -*-
"""E175: 只读守卫的自检（可独立运行）。

⚠️ **全程只在临时目录里操作，绝不碰游戏安装目录。**

验证四件事：
  1. 游戏的 `SerializationDirectory(location)`（默认 `mode='w'`）
     **确实会清空目录内容**（事故机制的复现）—— 只在临时目录里做；
  2. 显式 `mode='r'` **不会**改动任何东西；
  3. `guard_readonly` **能发现**目标的改动（删除 / 新增 / 修改）；
  4. 写模式的序列化对象**事后查不出** `mode`
     ⇒ 证明「构造时强制 `'r'`」是唯一可靠防线。

用法：
  python 证据脚本\\e175_guard_selftest.py
（需要游戏 lib 在 sys.path 上；脚本自己处理）
"""
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GAME = r"D:\SteamLibrary\steamapps\common\Unity of Command 2"
GAME_LIB = os.path.join(GAME, "lib")

sys.dont_write_bytecode = True
for _d in (GAME, GAME_LIB, os.path.join(GAME, "bin", "win64")):
    try:
        os.add_dll_directory(_d)
    except Exception:
        pass
sys.frozen = True
sys.executable = os.path.join(GAME, "uoc2.exe")
sys.path.insert(0, GAME_LIB)
sys.path.insert(0, HERE)

from _guard import (ReadonlyViolation, diff_snapshots, guard_readonly,  # noqa
                    read_only_dir, snapshot)

OUT = io.open(r"D:\MiniMax\_analysis\e175_out.txt", "w", encoding="utf-8")


def P(*a):
    OUT.write(" ".join(str(x) for x in a) + "\n")


def main():
    from tools.serialization import SerializationDirectory

    tmp = tempfile.mkdtemp(prefix="uoc2_e175_")
    try:
        # 1) 默认 mode 会清空目录内容
        v1 = os.path.join(tmp, "v1")
        os.makedirs(v1)
        keep = os.path.join(v1, "keep.txt")
        with open(keep, "w", encoding="utf-8") as f:
            f.write("hello")
        SerializationDirectory(v1)
        emptied = os.path.isdir(v1) and not os.path.exists(keep)
        P("[1] 默认 mode 是否清空目录内容: %s（期望 True）" % emptied)

        # 2) 显式 'r' 不改东西
        v2 = os.path.join(tmp, "v2")
        os.makedirs(v2)
        keep2 = os.path.join(v2, "keep.txt")
        with open(keep2, "w", encoding="utf-8") as f:
            f.write("hello")
        read_only_dir(v2)
        kept = os.path.exists(keep2)
        P("[2] 显式 mode='r' 是否保留内容: %s（期望 True）" % kept)

        # 3) 守卫能发现改动
        caught = False
        try:
            guard_readonly([v2], lambda: os.remove(keep2))
        except ReadonlyViolation:
            caught = True
        P("[3] 守卫能否发现删除: %s（期望 True）" % caught)

        # 3b) 事故的真实形态（目录还在、内容被清空）能否被发现
        v3 = os.path.join(tmp, "v3")
        os.makedirs(v3)
        for i in range(3):
            with open(os.path.join(v3, "g%d.txt" % i), "w",
                      encoding="utf-8") as f:
                f.write("y" * 50)
        before = snapshot(v3)
        shutil.rmtree(v3)
        os.makedirs(v3)
        d = diff_snapshots(before, snapshot(v3))
        P("[3b] 清空但目录还在 ⇒ 快照能否发现: %s（期望 True）"
          % ("True" if d else "False"))

        # 4) 写模式对象事后查不出 mode
        probe = SerializationDirectory(os.path.join(tmp, "x"), "w")
        detectable = getattr(probe, "mode", None) is not None
        P("[4] 写模式对象能否事后查出 mode: %s（期望 False）" % detectable)

        ok = emptied and kept and caught and d and (not detectable)
        P("")
        P("自检结果: %s" % ("✅ 全部符合预期" if ok else "❌ 有不符合预期"))
        OUT.close()
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
