# -*- coding: utf-8 -*-
"""U191 护栏：单位明细页可改「补给来源」（`supplied_by` 0–3）。

**研究结论（字节码取证）**：`supplied_by` 是**补给来源类型**：

| 值 | 来源 | 引擎里写入的地方 |
|---|---|---|
| 0 | 标准补给（自己在补给线上） | `apply_supply` → `_fully_supply_unit(0)` |
| 1 | HQ 技能应急补给 | `hq_unit._apply` → `_fully_supply_unit(1)` |
| 2 | 空中补给（战区资产） | `theater_assets._apply` → `_fully_supply_unit(2)` |
| 3 | 吃到（被夺取的）敌方补给中继 | `move._apply_after_move` → `_fully_supply_unit(3)` |

* schema：`Required(nonnegative_int_schema, default=0)` ⇒ 写 0–3 合法，存档不会打不开；
* 游戏**确实检测**它：`in_supply_standard` = `supply == 3 且 supplied_by == 0`
  ⇒ 决定这个单位**算不算在标准补给中** ⇒ 总部能不能调拨 / 重组 / 部署它
  （`hq.pyc` 8 个函数 + `hq_force_pool._check_action` + AI 评估）。

**这些测试守着**

① 核心库放开 `supplied_by`（白名单 + 范围 0–3 + 中文名 + 风险标记）；
② 视图带出 `supplied_by`；
③ 改它真能写盘、读回来就是新值；越界被拦；
④ 界面有「补给来源」卡与四个来源选项；
⑤ node 真跑 `setUnitSuppliedBy` ⇒ 待应用参数与 base 正确。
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
                                         UNIT_FIELD_CN, UNIT_FIELD_RANGE,
                                         UNIT_FIELD_RISKY)

from ._fixtures import make_save  # noqa: E402

WEB = REPO / "src" / "save_modifier_web" / "web"


class CoreAllowsSuppliedByTest(unittest.TestCase):
    """① 核心库口径。"""

    def test_supplied_by_is_writable(self):
        self.assertIn("supplied_by", UNIT_FIELD_ALLOWED)

    def test_the_range_is_the_four_known_sources(self):
        """范围 = 引擎实际写入的四个来源（0/1/2/3）。"""
        self.assertEqual((0, 3), UNIT_FIELD_RANGE["supplied_by"])

    def test_it_has_a_chinese_name(self):
        self.assertIn("supplied_by", UNIT_FIELD_CN)

    def test_it_is_marked_risky_out_of_battle(self):
        """回合开始的补给结算会把它重标成 0 ⇒ 必须带风险标记。"""
        self.assertIn("supplied_by", UNIT_FIELD_RISKY)


class ViewTest(unittest.TestCase):
    """② 视图带出。"""

    def test_the_view_carries_the_supply_source(self):
        tmp = Path(tempfile.mkdtemp(prefix="u191_view_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = make_save(tmp / "s.usg")
        paths = CorePaths.discover()
        with open_save(str(path), paths) as save:
            view = save.view(catalog=Catalog(paths))
        self.assertTrue(view.units, "视图里没有单位")
        self.assertIsNotNone(view.units[0].supplied_by,
                             "视图里没有 supplied_by ⇒ 界面拿不到来源")


class CoreWriteTest(unittest.TestCase):
    """③ 写盘与越界。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="u191_write_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.save_path = make_save(self.tmp / "s.usg")
        self.paths = CorePaths.discover()
        self.catalog = Catalog(self.paths)

    def _save(self):
        return open_save(str(self.save_path), self.paths)

    def _first_unit(self):
        with zipfile.ZipFile(self.save_path) as zf:
            units = yaml.safe_load(zf.read("units.yml"))
        return units[0]["id"], units[0].get("supplied_by")

    def test_changing_the_source_is_written_to_the_save(self):
        uid, old = self._first_unit()
        new = 0 if (old or 0) != 0 else 3
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.unit_field(uid, "supplied_by", new)],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            units = yaml.safe_load(zf.read("units.yml"))
        got = next(u["supplied_by"] for u in units if u["id"] == uid)
        self.assertEqual(new, got, "写盘后补给来源不是新值")

    def test_out_of_range_is_rejected(self):
        uid, _old = self._first_unit()
        for bad in (-1, 4):
            with self._save() as save:
                plan = save.plan_edit(
                    [Edit.unit_field(uid, "supplied_by", bad)],
                    catalog=self.catalog)
            self.assertFalse(plan.ok, "supplied_by=%s 应该被拦" % bad)
            self.assertTrue(plan.errors)


class FrontendTest(unittest.TestCase):
    """④ 界面。"""

    @classmethod
    def setUpClass(cls):
        cls.html = io.open(os.path.join(WEB, "index.html"),
                           encoding="utf-8", newline="").read()

    def test_the_card_sits_next_to_the_supply_card(self):
        i = self.html.index("function unitCombatFieldsHTML(u)")
        j = self.html.index("\n}", i)
        block = self.html[i:j]
        self.assertIn('id="st_supply_', block)
        self.assertIn('id="st_supplied_by_', block)

    def test_the_four_sources_are_offered(self):
        for text in ('L("标准补给（自己补给线）")', 'L("HQ 应急补给")',
                     'L("空中补给")', 'L("敌方补给（夺取补给中继）")'):
            self.assertIn(text, self.html, "缺来源文案：%s" % text)
        self.assertIn('onchange="setUnitSuppliedBy(', self.html)

    def test_the_change_goes_through_the_unit_field_channel(self):
        i = self.html.index("function setUnitSuppliedBy(")
        block = self.html[i:i + 900]
        self.assertIn('field:"supplied_by"', block)
        self.assertIn('uKey(unitId,"supplied_by")', block)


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


@unittest.skipUnless(shutil.which("node") is not None, "本机没有 node")
class SetUnitSuppliedByBehaviourTest(unittest.TestCase):
    """⑤ node 真跑。"""

    def _run(self, steps, src=0):
        tmp = Path(tempfile.mkdtemp(prefix="u191_js_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        html = io.open(os.path.join(WEB, "index.html"), encoding="utf-8",
                       newline="").read()
        i = html.index("function setUnitSuppliedBy(")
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
for(const s of STEPS){ setUnitSuppliedBy(1, s); }
console.log(JSON.stringify(QUEUED));
""" % (json.dumps({"units": [{"id": 1, "supplied_by": src}]}, ensure_ascii=False),
       json.dumps(steps, ensure_ascii=False))
        js = tmp / "h.js"
        js.write_text(code, encoding="utf-8", newline="")
        r = subprocess.run(["node", str(js)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(0, r.returncode, "node 跑失败：%s" % r.stderr[-800:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_picking_a_source_queues_the_right_edit(self):
        got = self._run(["3"])
        self.assertEqual(1, len(got), "没排进待应用：%s" % got)
        q = got[0]
        self.assertEqual("unit_field", q["kind"])
        self.assertEqual({"unit_id": 1, "field": "supplied_by", "value": 3},
                         q["params"])
        self.assertEqual(0, q["base"], "base 必须是**存档原值**")
        self.assertIn("1", q["label"])

    def test_picking_the_same_source_queues_nothing(self):
        got = self._run(["0"], src=0)
        self.assertEqual([], got, "选了原值还排了一条待应用")


if __name__ == "__main__":
    unittest.main()
