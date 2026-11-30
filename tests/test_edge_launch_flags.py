# -*- coding: utf-8 -*-
"""护栏：Edge 启动参数**两处必须一致**，且必须带收紧 profile 体积的开关。

**为什么需要这条测试**

Edge 有**两处**会拉起浏览窗口：

* `src/save_modifier_web/server.py` —— `run_web.bat` / 直接 `python -m save_modifier_web.server`；
* `tools/launcher/Launcher.cs` —— 玩家点的那个 exe（**实际发布走的是这条**）。

两处参数各写各的 ⇒ 收紧只做了一边，玩家实际用的那条路没收紧
（v1.4.2 的「Edge 首进程退 ⇒ 误判用户关窗 ⇒ 杀服务」就是启动器与服务器行为分叉造成的）
⇒ 这里把「两处开关集合相同」和「必须带收紧开关」冻住。

**收紧的理由（实测）**

这个 profile（`data/cache/edge`）是**修改器专属**的，Edge 首次初始化它会写一堆
**页面根本用不到**的东西：

* **账号里的扩展清单** —— 实测装进 **17 个 / 118 MB**（Grammarly 47.8 MB、另一个 24.2 MB…）
  ⇒ 这是最大的头；页面是纯本地 HTML/JS，一个扩展都不需要；
* AI 模型 20 MB（`Edge Entity Extraction`）+ 组件包 16 MB（`component_crx_cache`）；
* 而**页面自己**的缓存只有 ~6 MB
  （贴图走 `Cache-Control: no-store`，游戏里 268.8 MB 的贴图一张都不落盘）。

三个开关：

* `--disable-extensions` ⇒ 扩展一个都不装（实测 `Default/Extensions` = 0 MB）；
* `--disable-component-update` ⇒ 不再拉 Edge 的组件/模型（单项实测 53 MB → 19 MB）；
* `--disk-cache-size=16` ⇒ 磁盘缓存限死 16 MB（单项实测再省 ~4 MB）。

三项合计 ⇒ profile **171 MB → 15 MB**（`BrowserMetrics` 那 4 MB 是 Edge 自己的遥测，省不掉）。
"""
from __future__ import annotations

import io
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SERVER_PY = REPO / "src" / "save_modifier_web" / "server.py"
LAUNCHER_CS = REPO / "tools" / "launcher" / "Launcher.cs"

#: 必须带的收紧开关（少了任一个 ⇒ profile 会重新长回 ~50 MB 量级）。
REQUIRED = ("--disable-extensions", "--disable-component-update",
            "--disk-cache-size=16")


def _read(p: Path) -> str:
    with io.open(p, "r", encoding="utf-8") as f:
        return f.read()


def _region(text: str, start: str, end: str) -> str:
    i = text.index(start)
    j = text.index(end, i)
    return text[i:j]


def _options(region: str) -> set:
    return set(re.findall(r"--[a-z][a-z0-9-]*", region))


class EdgeLaunchFlags(unittest.TestCase):
    def test_server_and_launcher_use_same_options(self):
        """两处 Edge 启动开关必须完全一致（防止只改一边）。"""
        s = _region(_read(SERVER_PY),
                    "proc = subprocess.Popen(",
                    "stdout=subprocess.DEVNULL")
        c = _region(_read(LAUNCHER_CS), "psi.Arguments =", ";")
        self.assertEqual(_options(s), _options(c))

    def test_required_tightening_options_present(self):
        """两处都必须带收紧 profile 体积的开关，且缓存上限值一致。"""
        s = _region(_read(SERVER_PY),
                    "proc = subprocess.Popen(",
                    "stdout=subprocess.DEVNULL")
        c = _region(_read(LAUNCHER_CS), "psi.Arguments =", ";")
        for opt in REQUIRED:
            self.assertIn(opt, s, "server.py 少了 %s" % opt)
            self.assertIn(opt, c, "Launcher.cs 少了 %s" % opt)
        self.assertIn("--disk-cache-size=16", s)
        self.assertIn("--disk-cache-size=16", c)


if __name__ == "__main__":
    unittest.main()
