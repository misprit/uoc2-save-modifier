# -*- coding: utf-8 -*-
"""给分语言文案加一条约定护栏：**英文版不许出现国产杀软名**。

**为什么**（作者 2026-12-03 拍板）

Steam 创意工坊的描述**按语言分槽**（官方 `ISteamUGC::SetItemUpdateLanguage`），
所以英文描述是给**英文玩家**看的。而 360 / 火绒 / 腾讯电脑管家这类**国产杀软**
对英文玩家毫无意义，列出来只会让人困惑 ⇒ 英文版只写泛化表述
（"Security software may block …"），**具体名字留在中文版**。

⇒ 这条护栏把「英文槽不许再冒出国产杀软名」冻住，防止以后
同步线上文案时把中文段落整段复制过去（那正是同步时最容易犯的错）。
"""
from __future__ import annotations

import io
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ITEM = REPO / "steam" / "item"

#: 国产杀软名（英文槽里一律不许出现）
CN_SECURITY_SOFTWARE = (
    "360",
    "Huorong",
    "Tencent PC Manager",
    "火绒",
    "腾讯电脑管家",
    "360 安全卫士",
)


def _read(p: Path) -> str:
    with io.open(p, "r", encoding="utf-8") as f:
        return f.read()


class EnglishSlotNoChineseAV(unittest.TestCase):
    """英文描述里不许出现国产杀软的具体名字。"""

    def test_english_description_has_no_cn_security_software_names(self):
        text = _read(ITEM / "description.en.md")
        for name in CN_SECURITY_SOFTWARE:
            self.assertNotIn(name, text,
                             "英文描述里出现了国产杀软名 %r —— 英文槽只写泛化表述"
                             "（具体名字留在中文版）" % name)

    def test_english_description_still_mentions_security_software(self):
        """泛化表述必须还在 —— 别把整段杀毒提示删了（那是真问题，要留着）。"""
        text = _read(ITEM / "description.en.md")
        self.assertIn("Security software", text)
        self.assertIn("trust list", text)

    def test_chinese_description_keeps_specific_names(self):
        """中文版**保留**具体杀软名 —— 中文玩家确实会碰到这些。"""
        text = _read(ITEM / "description.zh-CN.md")
        self.assertTrue(
            any(n in text for n in CN_SECURITY_SOFTWARE),
            "中文版应保留国产杀软的具体名字（360 / 火绒 / 腾讯电脑管家）")


if __name__ == "__main__":
    unittest.main()
