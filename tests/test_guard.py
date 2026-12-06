# -*- coding: utf-8 -*-
"""只读守卫 `_guard` 的单元测试（**全部在临时目录**里做，绝不碰游戏目录）。

背景（2026-12-06 实测）：守卫原本只比 mtime；「刚建的文件立刻覆写」有
188/200 的概率落在同一个时钟 tick 内 ⇒ mtime 不变 ⇒ 检测不到。
⇒ 守卫必须**同时比对文件大小**。
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "docs" / "证据脚本"))

from _guard import diff_snapshots, snapshot  # noqa: E402


class TestSnapshot(unittest.TestCase):
    def test_records_count_size_and_each_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("12345", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "b.txt").write_text("xy", encoding="utf-8")

            s = snapshot(str(root))
            self.assertTrue(s["exists"])
            self.assertEqual(s["count"], 2)
            self.assertEqual(s["size"], 7)
            self.assertIn(os.path.join("a.txt"), s["files"])
            self.assertIn(os.path.join("sub", "b.txt"), s["files"])

    def test_missing_directory_is_an_empty_snapshot(self):
        s = snapshot(os.path.join(tempfile.gettempdir(), "肯定不存在的目录_xyz"))
        self.assertFalse(s["exists"])
        self.assertEqual(s["count"], 0)
        self.assertEqual(s["files"], {})


class TestDiffSnapshots(unittest.TestCase):
    def test_identical_snapshots_have_no_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.txt").write_text("x", encoding="utf-8")
            b = snapshot(tmp)
            self.assertEqual(diff_snapshots(b, snapshot(tmp)), [])

    def test_added_and_removed_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("x", encoding="utf-8")
            before = snapshot(tmp)

            (root / "b.txt").write_text("y", encoding="utf-8")
            added = diff_snapshots(before, snapshot(tmp))
            self.assertTrue(any("新增" in m for m in added), added)

            (root / "b.txt").unlink()
            (root / "a.txt").unlink()
            removed = diff_snapshots(before, snapshot(tmp))
            self.assertTrue(any("删除" in m for m in removed), removed)

    def test_mtime_change_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.txt"
            p.write_text("x", encoding="utf-8")
            before = snapshot(tmp)
            st = p.stat()
            os.utime(p, (st.st_atime + 10, st.st_mtime + 10))
            d = diff_snapshots(before, snapshot(tmp))
            self.assertTrue(any("修改" in m for m in d), d)

    def test_size_change_with_unchanged_mtime_is_reported(self):
        """⚠️ 核心回归：同 tick 内改写 ⇒ mtime 不变，**大小变化也必须被发现**。"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.txt"
            p.write_text("y", encoding="utf-8")
            st = p.stat()
            before = snapshot(tmp)

            # 改写成不同长度，再把 mtime **强行还原** ⇒ 只有大小能区分
            p.write_text("被改写成长一些的内容", encoding="utf-8")
            os.utime(p, (st.st_atime, st.st_mtime))
            self.assertEqual(p.stat().st_mtime, st.st_mtime, "前提：mtime 真的没变")

            d = diff_snapshots(before, snapshot(tmp))
            self.assertTrue(d, "大小变了但 mtime 未变 ⇒ 守卫必须报告")
            self.assertTrue(any("a.txt" in m for m in d), d)


if __name__ == "__main__":
    unittest.main()
