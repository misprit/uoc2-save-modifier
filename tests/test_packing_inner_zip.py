# -*- coding: utf-8 -*-
"""护栏：`packing.rewrite_inner_zip` —— 改写 **内层 ZIP**（`games/<场景>/archive`）。

**为什么需要它**

`games/<场景>/archive` 是**二层 ZIP**：外层 `.usg` 里的一个条目，内容本身又是一个
ZIP（里面是每个回合/阶段的快照目录）。`repack_overlay` 只按**外层条目**覆盖，
改不了内层 —— 而「加回合」必须同步改内层每个 `<快照>/main.yml` 的
`base_num_turns`，否则**游戏内撤销会把回合上限改回旧值**
（`hard_set_state_on_ar_ord` 用快照覆盖 `base_num_turns`，字节码实证）。

**这些测试守着**

① 条目清单与**顺序**不变（游戏 `_add_history_archive` 靠 `all_files()` 遍历）；
② **只换** `replacements` 里的条目，其余条目**逐字节不变**（npz / ar_list 等）；
③ **元数据**保留（`compress_type` / `external_attr` / `create_system` / `date_time`）；
④ 不新增目录条目；
⑤ `replacements` 为空 ⇒ **原样返回**（不重打包）；
⑥ 内层不是 ZIP ⇒ `BadZipFile`；`replacements` 里有不存在的条目 ⇒ `ValueError`。
"""

import io
import unittest
import zipfile

from save_modifier_core.packing import rewrite_inner_zip

STAMP = (2026, 11, 25, 11, 58, 46)


def make_inner(entries: dict[str, bytes]) -> bytes:
    """造一个像游戏 archive 的内层 ZIP（同一时间戳、0o600、无目录条目）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            zi = zipfile.ZipInfo(name, date_time=STAMP)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            zi.create_system = 0
            z.writestr(zi, data)
    return buf.getvalue()


BASE = {
    "turn_01_phase_00_axis/main.yml": b"base_num_turns: 8\nturn: 1\n",
    "turn_01_phase_00_axis/ar_list.yml": b"- ar_ord: 0\n  ar_type: start_turn\n",
    "turn_01_phase_00_axis/fow.npz": b"\x93NUMPY\x00\x01\x02fake-npz",
    "turn_01_phase_01_soviet/main.yml": b"base_num_turns: 8\nturn: 1\n",
}


class RewriteInnerZip(unittest.TestCase):
    def test_order_and_entry_list_unchanged(self):
        raw = make_inner(BASE)
        new = rewrite_inner_zip(raw, {"turn_01_phase_00_axis/main.yml":
                                      b"base_num_turns: 17\nturn: 1\n"})
        with zipfile.ZipFile(io.BytesIO(raw)) as a, \
                zipfile.ZipFile(io.BytesIO(new)) as b:
            self.assertEqual(a.namelist(), b.namelist())

    def test_only_replaced_entry_changes(self):
        raw = make_inner(BASE)
        new = rewrite_inner_zip(raw, {"turn_01_phase_00_axis/main.yml":
                                      b"base_num_turns: 17\nturn: 1\n"})
        with zipfile.ZipFile(io.BytesIO(raw)) as a, \
                zipfile.ZipFile(io.BytesIO(new)) as b:
            for name in a.namelist():
                if name == "turn_01_phase_00_axis/main.yml":
                    self.assertEqual(b.read(name),
                                     b"base_num_turns: 17\nturn: 1\n")
                else:
                    self.assertEqual(a.read(name), b.read(name), name)

    def test_metadata_is_preserved(self):
        raw = make_inner(BASE)
        new = rewrite_inner_zip(raw, {"turn_01_phase_00_axis/main.yml":
                                      b"base_num_turns: 17\nturn: 1\n"})
        with zipfile.ZipFile(io.BytesIO(raw)) as a, \
                zipfile.ZipFile(io.BytesIO(new)) as b:
            for ia, ib in zip(a.infolist(), b.infolist()):
                self.assertEqual(ia.filename, ib.filename)
                self.assertEqual(ia.compress_type, ib.compress_type, ia.filename)
                self.assertEqual(ia.external_attr, ib.external_attr, ia.filename)
                self.assertEqual(ia.create_system, ib.create_system, ia.filename)
                self.assertEqual(ia.date_time, ib.date_time, ia.filename)

    def test_no_directory_entries_added(self):
        raw = make_inner(BASE)
        new = rewrite_inner_zip(raw, {"turn_01_phase_00_axis/main.yml": b"x: 1\n"})
        with zipfile.ZipFile(io.BytesIO(new)) as b:
            self.assertFalse(any(n.endswith("/") for n in b.namelist()))

    def test_empty_replacements_returns_raw_unchanged(self):
        raw = make_inner(BASE)
        self.assertIs(rewrite_inner_zip(raw, {}), raw)

    def test_missing_entry_name_raises(self):
        raw = make_inner(BASE)
        with self.assertRaises(ValueError):
            rewrite_inner_zip(raw, {"turn_99_phase_00_axis/main.yml": b"x: 1\n"})

    def test_not_a_zip_raises(self):
        with self.assertRaises(zipfile.BadZipFile):
            rewrite_inner_zip(b"this is not a zip at all", {"a": b"b"})


if __name__ == "__main__":
    unittest.main()
