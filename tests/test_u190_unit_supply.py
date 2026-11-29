# -*- coding: utf-8 -*-
"""U190 护栏：单位明细页的「补给」卡片（`supply` 0–3）。

**背景**：单位补给在存档里就是 `units.yml` 每条的一个整数 `supply`，
引擎 schema = `Required(int, Range(0, 3), default=0)`
（`lib/uoc2/state/entities/data_validation/unit.pyc`）。

**语义**（`UnitState.apply_mp_ap`，**回合开始**重算）：

| supply | 移动力 | 行动力 |
|---|---|---|
| 3 | 类型基础值 | 满 |
| 2 | 类型基础值 | 满（`supply >= 2`） |
| 1 | 类型基础值 | 无（`supply < 2`） |
| 0 | 类型基础值 **−1** | 无 |

游戏里「在补给中」的图标只认 `supply == 3`（`in_supply`）。

**这些测试守着**

① 核心库**早就允许改**这个字段（白名单 + 范围 0–3 + 「战斗外会被重算」的风险标记）；
② 改 `supply` 真能写盘、读回来就是新值；
③ 越界（−1 / 4）被拦；
④ 视图里带着 `supply`；
⑤ 界面有补给卡片（与移动力/行动力同在一处），四个档位都有文案；
⑥ 前端真跑一遍 `setUnitSupply` ⇒ 待应用的 params 正确、base 是存档原值。
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from save_modifier_core import Catalog, CorePaths, Edit, open_save  # noqa: E402
from save_modifier_core.handlers import (UNIT_FIELD_ALLOWED,  # noqa: E402
                                         UNIT_FIELD_RANGE, UNIT_FIELD_RISKY)
from save_modifier_web import server  # noqa: E402

from ._fixtures import make_save  # noqa: E402

WEB = REPO / "src" / "save_modifier_web" / "web"


class CoreAllowsSupplyTest(unittest.TestCase):
    """① 核心库口径。"""

    def test_supply_is_writable(self):
        self.assertIn("supply", UNIT_FIELD_ALLOWED)

    def test_the_range_matches_the_engine_schema(self):
        """范围 = 引擎 schema 的 `Range(0, 3)`。"""
        self.assertEqual((0, 3), UNIT_FIELD_RANGE["supply"])

    def test_supply_is_marked_risky_out_of_battle(self):
        """战斗外改会被游戏重算 ⇒ 必须带风险标记（界面也要提示）。"""
        self.assertIn("supply", UNIT_FIELD_RISKY)


class CoreWriteTest(unittest.TestCase):
    """②③ 写盘与越界。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="u190_supply_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.save_path = make_save(self.tmp / "s.usg")
        self.paths = CorePaths.discover()
        self.catalog = Catalog(self.paths)

    def _save(self):
        return open_save(str(self.save_path), self.paths)

    def _first_unit(self):
        with zipfile.ZipFile(self.save_path) as zf:
            units = yaml.safe_load(zf.read("units.yml"))
        return units[0]["id"], units[0].get("supply")

    def test_changing_supply_is_written_to_the_save(self):
        uid, old = self._first_unit()
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.unit_field(uid, "supply", 0 if old != 0 else 3)],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            units = yaml.safe_load(zf.read("units.yml"))
        got = next(u["supply"] for u in units if u["id"] == uid)
        self.assertEqual(0 if old != 0 else 3, got, "写盘后 supply 不是新值")

    def test_out_of_range_supply_is_rejected(self):
        uid, _old = self._first_unit()
        for bad in (-1, 4):
            with self._save() as save:
                plan = save.plan_edit(
                    [Edit.unit_field(uid, "supply", bad)],
                    catalog=self.catalog)
            self.assertFalse(plan.ok, "supply=%s 应该被拦" % bad)
            self.assertTrue(plan.errors)


class ViewTest(unittest.TestCase):
    """④ 视图带着 supply。"""

    def test_the_view_carries_the_supply_level(self):
        tmp = Path(tempfile.mkdtemp(prefix="u190_view_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = make_save(tmp / "s.usg")
        paths = CorePaths.discover()
        with open_save(str(path), paths) as save:
            view = save.view(catalog=Catalog(paths))
        units = view.units
        self.assertTrue(units, "视图里没有单位")
        self.assertIsNotNone(units[0].supply,
                             "视图里没有 supply ⇒ 界面拿不到档位")


class FrontendTest(unittest.TestCase):
    """⑤ 界面卡片。"""

    @classmethod
    def setUpClass(cls):
        cls.html = io.open(os.path.join(WEB, "index.html"),
                           encoding="utf-8", newline="").read()

    def test_the_card_sits_next_to_mp_and_ap(self):
        """补给卡片与移动力/行动力在**同一个函数**里（单位明细页那一组）。"""
        i = self.html.index("function unitCombatFieldsHTML(u)")
        j = self.html.index("\n}", i)
        block = self.html[i:j]
        self.assertIn('id="st_supply_', block, "补给卡片不在单位明细页那组卡片里")
        self.assertIn('id="st_mp_', block)
        self.assertIn('id="st_ap_', block)

    def test_the_four_levels_are_offered(self):
        for text in ('L("满补给")', 'L("刚断供（还能动）")',
                     'L("断供（不能动）")', 'L("断供（不能动，移动力 -1）")'):
            self.assertIn(text, self.html, "缺档位文案：%s" % text)
        self.assertIn('onchange="setUnitSupply(', self.html)

    def test_the_change_goes_through_the_unit_field_channel(self):
        """走 `unit_field` ⇒ 核心库的白名单/范围/风险警告全都生效。"""
        i = self.html.index("function setUnitSupply(")
        block = self.html[i:i + 900]
        self.assertIn('field:"supply"', block)
        self.assertIn('uKey(unitId,"supply")', block)


HARNESS_JS = r"""
var VIEW = null;
var SEL = {};
var PENDING = [];
var QUEUED = [];
function L(zh){ return zh; }
function L2(key){
  let s = key;
  const args = Array.prototype.slice.call(arguments, 1);
  args.forEach(function(a, i){ s = s.split("{" + i + "}").join(a); });
  return s;
}
function uKey(id, field){ return "unit_field:" + id + ":" + field; }
function pendingVal(kind, key, def){
  for(const p of PENDING){ if(p.kind===kind && p.key===key) return p.value; }
  return def;
}
function queueEdit(kind, key, params, base, value, label){
  QUEUED.push({kind:kind, key:key, params:params, base:base, value:value, label:label});
}
function refreshUnitCombatFields(u){}
"""

NODE_AVAILABLE = shutil.which("node") is not None


@unittest.skipUnless(NODE_AVAILABLE, "本机没有 node")
class SetUnitSupplyBehaviourTest(unittest.TestCase):
    """⑥ 前端真跑一遍（node）：参数、base、label 都要对。"""

    def _run(self, steps):
        tmp = Path(tempfile.mkdtemp(prefix="u190_js_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        js = tmp / "h.js"
        html = io.open(os.path.join(WEB, "index.html"), encoding="utf-8",
                       newline="").read()
        # 只取 setUnitSupply 这一段函数
        i = html.index("function setUnitSupply(")
        depth = 0
        started = False
        j = i
        for k in range(i, len(html)):
            c = html[k]
            if c == "{":
                depth += 1
                started = True
            elif c == "}":
                depth -= 1
                if started and depth == 0:
                    j = k + 1
                    break
        code = HARNESS_JS + html[i:j] + """
VIEW = %s;
const STEPS = %s;
const u = VIEW.units.find(x=>x.id===1);
for(const s of STEPS){ setUnitSupply(1, s); }
console.log(JSON.stringify(QUEUED));
""" % (json.dumps({"units": [{"id": 1, "supply": 3}]}, ensure_ascii=False),
       json.dumps(steps, ensure_ascii=False))
        js.write_text(code, encoding="utf-8", newline="")
        cfg = tmp / "cfg.json"
        cfg.write_text(json.dumps({"steps": steps}, ensure_ascii=False),
                       encoding="utf-8", newline="")
        r = subprocess.run(["node", str(js), str(cfg)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        self.assertEqual(0, r.returncode, "node 跑失败：%s" % r.stderr[-800:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_picking_a_level_queues_the_right_edit(self):
        got = self._run(["0"])
        self.assertEqual(1, len(got), "没排进待应用：%s" % got)
        q = got[0]
        self.assertEqual("unit_field", q["kind"])
        self.assertEqual({"unit_id": 1, "field": "supply", "value": 0},
                         q["params"])
        self.assertEqual(3, q["base"], "base 必须是**存档原值**")
        self.assertIn("1", q["label"])

    def test_picking_the_same_level_queues_nothing(self):
        """选回原值 ⇒ 不该留一条「改了等于没改」的待应用。"""
        got = self._run(["3"])
        self.assertEqual([], got, "选了原值还排了一条待应用")


if __name__ == "__main__":
    unittest.main()
