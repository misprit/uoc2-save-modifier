# -*- coding: utf-8 -*-
"""护栏：Steam 创意工坊的**分语言文案**（标题/描述按语言分槽）。

**背景（2026-12-03 实测）**

Steam 创意工坊物品的标题/描述**按语言分槽存放**（官方 `ISteamUGC`：
`SetItemUpdateLanguage` —— *"Sets the language of the title and description
that will be set in this item update … if this is not set then english is
assumed"*）。实测社区物品 `3596857088` 在 `l=english` 与 `l=schinese` 下
返回**不同的标题与描述** ⇒ 普通社区作者也能用这套机制。

**为什么仓库要拆成两份源文件**

SteamCMD 的 VDF **没有语言字段**（官方键只有 appid / publishedfileid /
contentfolder / previewfile / visibility / title / description / changenote）
⇒ SteamCMD 一次只能写一个槽（english）⇒ 别的语言必须在
**Steam 客户端 / 社区网页的编辑窗口**里逐语言填 ⇒ 那就得在仓库里
**按语言分文件**，否则没法「把这一份中文复制到中文槽」。

**这些测试守着**

① 四个源文件都在、都非空；
② 描述里**不许有 ASCII 直双引号** —— VDF 的 KeyValues 解析器会把它
   当字符串结束 ⇒ **描述被静默截断**（实测 1198 / 3780 字符）；
③ 描述里**不许有 Markdown 粗体 `**`** —— Steam 描述走 BBCode，
   `**x**` 会**原样显示星号**（实测线上就是这样）⇒ 只能用 `[b]x[/b]`；
④ 描述里必须留 `{version}` 占位符 —— 否则版本号会写死在文案里、
   下个版本就过期（实测线上曾写着 1.5.1 而包已是 1.5.2）；
⑤ `tools/steam_build.py` 的 `--lang` 取到的必须是**对应那一份**文件。
"""
from __future__ import annotations

import importlib.util
import io
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ITEM = REPO / "steam" / "item"
SB_PATH = REPO / "tools" / "steam_build.py"

LANG_FILES = {
    "en": ("title.en.txt", "description.en.md"),
    "zh-CN": ("title.zh-CN.txt", "description.zh-CN.md"),
}


def _load_steam_build():
    spec = importlib.util.spec_from_file_location("steam_build_under_test",
                                                  SB_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(p: Path) -> str:
    with io.open(p, "r", encoding="utf-8") as f:
        return f.read()


class SteamMultilangAssets(unittest.TestCase):
    def test_all_language_files_exist_and_non_empty(self):
        """四种语言文件都在、都非空。"""
        for lang, (t, d) in LANG_FILES.items():
            for name in (t, d):
                p = ITEM / name
                self.assertTrue(p.is_file(), "缺少 %s（%s）" % (name, lang))
                self.assertTrue(p.read_text(encoding="utf-8").strip(),
                                "%s 是空的" % name)

    def test_no_ascii_double_quote_in_descriptions(self):
        """描述里不许有 ASCII 直双引号（会把 VDF 里的描述截断）。"""
        for lang, (_, d) in LANG_FILES.items():
            text = _read(ITEM / d)
            self.assertNotIn('"', text,
                             "%s 里有 ASCII 直双引号 —— 改成中文弯引号 “ ”" % d)

    def test_no_markdown_bold_in_descriptions(self):
        """描述里不许有 Markdown 粗体 `**`（Steam 走 BBCode，会原样显示）。"""
        for lang, (_, d) in LANG_FILES.items():
            text = _read(ITEM / d)
            self.assertNotIn("**", text,
                             "%s 里有 Markdown 粗体 —— 改成 [b]…[/b]" % d)

    def test_version_placeholder_present(self):
        """描述里必须留 {version} 占位符（版本号不能写死）。"""
        for lang, (_, d) in LANG_FILES.items():
            text = _read(ITEM / d)
            self.assertIn("{version}", text,
                          "%s 里没有 {version} 占位符" % d)

    def test_titles_are_single_line_and_short_enough(self):
        """标题取首行；Steam 标题上限 128 字符。"""
        for lang, (t, _) in LANG_FILES.items():
            lines = [x for x in _read(ITEM / t).splitlines() if x.strip()]
            self.assertEqual(len(lines), 1, "%s 应只有一行标题" % t)
            self.assertLessEqual(len(lines[0]), 128, "%s 标题超 128 字符" % t)

    def test_build_tool_lang_selects_the_right_file(self):
        """--lang 取到的必须是**对应那一份**源文件。"""
        sb = _load_steam_build()
        for lang, (t, d) in LANG_FILES.items():
            title, description = sb.read_texts(lang, "9.9.9")
            want_title = _read(ITEM / t).strip().splitlines()[0]
            want_desc = _read(ITEM / d).strip().replace("{version}", "9.9.9")
            self.assertEqual(title, want_title, "lang=%s 取错了标题" % lang)
            self.assertEqual(description, want_desc, "lang=%s 取错了描述" % lang)

    def test_build_tool_placeholder_is_substituted(self):
        """{version} 必须被替换掉，不能原样进 VDF。"""
        sb = _load_steam_build()
        _title, description = sb.read_texts("en", "1.2.3")
        self.assertNotIn("{version}", description)
        self.assertIn("1.2.3", description)


if __name__ == "__main__":
    unittest.main()
