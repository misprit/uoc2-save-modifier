# -*- coding: utf-8 -*-
"""U193 护栏：总部页可改「本回合是否已移动」（`moved`）。

**研究结论（引擎字节码 + 真实存档取证）**

用户的需求是「HQ 一回合只能移动一次，能不能在存档里改这个状态」。

* `moved` 是**战役层根 `hqs.yml`** 的字段，不是战斗层那份 ——
  `data_validation/hq.pyc` 的 `campaign_hq_schema` 里
  `'moved': Required(bool, default=False)`；
* 战斗层 `games/<场景>/hqs.yml` 在**进行中的战斗**里只是
  **参战 HQ 的 id 名单**（实测 `[20, 21, 22, 37]`，12/12 个在战斗的存档都是这个形状），
  **不是状态表** ⇒ 改它没有意义（那是**只读**层）；
* 引擎续战路径 `Gamelike._load_entities` 走的是 **id 名单分支**
  ⇒ `campaign.allocate_hq(id)` ⇒ 总部对象来自**根 `hqs.yml`**；
* 语义：`HQMove.check_action` 里 `if hq.moved: raise 'HQ already moved in this turn!'`
  ⇒ 置 True = 该总部本回合不能再移动；置 False = 允许它再移动一次；
* `Game.set_hqs_data`（回合开始）把 `moved` 复位为 False
  ⇒ 改动**只对当前这一回合有效**（下一回合游戏自己会清）；
* `moved` **只在战斗进行中**有意义 ⇒ 不在战斗里这张卡不显示；
* 用户 2026-11-29：「若是不好区分我方和敌方。都可以开放这个功能」
  ⇒ 我方 / 敌方**都开放**（战斗层的总部条目里没有 faction 字段，本来也难分）。

**这些测试守着**

① 核心库放开 `moved`（白名单 + 布尔字段集合 + 布尔值硬校验）；
② 视图带出 `moved`；
③ 改它真能写盘、读回来就是新值；非布尔值被拦；
④ 界面有「本回合是否已移动」卡与两个状态，且只在战斗中显示；
⑤ node 真跑 `setHqMoved` ⇒ 待应用参数与 base 正确。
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
from save_modifier_core.handlers import HQ_FIELD_ALLOWED, HQ_FIELD_BOOL  # noqa: E402

from ._fixtures import make_save  # noqa: E402

WEB = REPO / "src" / "save_modifier_web" / "web"


class CoreAllowsMovedTest(unittest.TestCase):
    """① 核心库口径。"""

    def test_moved_is_writable(self):
        self.assertIn("moved", HQ_FIELD_ALLOWED)

    def test_it_is_declared_boolean(self):
        """布尔字段集合里有它 ⇒ 校验走 `isinstance(value, bool)` 那条分支
        （游戏 schema 是 `bool`，写 0/1 会被 voluptuous 拒）。"""
        self.assertIn("moved", HQ_FIELD_BOOL)

    def test_the_game_schema_expects_a_boolean(self):
        """⚠️ 这条是**取证锚点**：如果哪天游戏的 `moved` 变成别的类型，
        这个开关的写法就得跟着改（写错类型 ⇒ 存档打不开）。"""
        self.assertEqual({"moved"}, HQ_FIELD_BOOL)


class ViewTest(unittest.TestCase):
    """② 视图带出。"""

    def test_the_view_carries_the_moved_flag(self):
        tmp = Path(tempfile.mkdtemp(prefix="u193_view_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = make_save(tmp / "s.usg")
        paths = CorePaths.discover()
        with open_save(str(path), paths) as save:
            view = save.view(catalog=Catalog(paths))
        self.assertTrue(view.hqs, "视图里没有总部")
        self.assertIsNotNone(view.hqs[0].moved,
                             "视图里没有 moved ⇒ 界面拿不到这个标志")


class CoreWriteTest(unittest.TestCase):
    """③ 写盘与校验。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="u193_write_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.save_path = make_save(self.tmp / "s.usg")
        self.paths = CorePaths.discover()
        self.catalog = Catalog(self.paths)

    def _save(self):
        return open_save(str(self.save_path), self.paths)

    def _first_hq(self):
        with zipfile.ZipFile(self.save_path) as zf:
            hqs = yaml.safe_load(zf.read("hqs.yml"))
        return hqs[0]["id"], hqs[0].get("moved")

    def test_changing_the_flag_is_written_to_the_save(self):
        hq_id, old = self._first_hq()
        new = not bool(old)
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.hq_field(hq_id, "moved", new)],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            hqs = yaml.safe_load(zf.read("hqs.yml"))
        got = next(h["moved"] for h in hqs if h["id"] == hq_id)
        self.assertIs(new, got, "写盘后 moved 不是新值")

    def test_the_value_stays_a_boolean_in_the_file(self):
        """写出去必须是 YAML 的 true/false（不是 0/1）——
        游戏的 schema 是 `bool`，写成整数会让存档打不开。"""
        hq_id, _old = self._first_hq()
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.hq_field(hq_id, "moved", True)],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        with zipfile.ZipFile(self.save_path) as zf:
            raw = zf.read("hqs.yml").decode("utf-8")
        self.assertIn("moved: true", raw, raw[:400])

    def test_a_non_boolean_is_rejected(self):
        """整数 / 字符串都不行（游戏的 schema 只收 bool）。"""
        hq_id, _old = self._first_hq()
        for bad in (1, 0, "true", None):
            with self._save() as save:
                plan = save.plan_edit(
                    [Edit.hq_field(hq_id, "moved", bad)],
                    catalog=self.catalog)
            self.assertFalse(plan.ok, "moved=%r 应该被拦" % (bad,))
            self.assertTrue(plan.errors)

    def test_it_is_written_to_the_campaign_layer_not_the_battle_layer(self):
        """⚠️ **写盘位置**的护栏：`moved` 在**战役层根 hqs.yml**，
        战斗层那份只是参战 id 名单（`list[int]`）⇒ 绝不能去动它。"""
        hq_id, _old = self._first_hq()
        with self._save() as save:
            plan = save.plan_edit(
                [Edit.hq_field(hq_id, "moved", True)],
                catalog=self.catalog)
        self.assertTrue(plan.ok, plan.errors)
        with self._save() as save:
            res = save.commit(plan)
        self.assertTrue(res.ok, res.errors)
        self.assertIn("hqs.yml", plan.changed_entries)
        for entry in plan.changed_entries:
            self.assertFalse(entry.startswith("games/"),
                             "改了战斗层的 %s ⇒ 那是参战 id 名单（只读）" % entry)


class FrontendTest(unittest.TestCase):
    """④ 界面。"""

    @classmethod
    def setUpClass(cls):
        cls.html = io.open(os.path.join(WEB, "index.html"),
                           encoding="utf-8", newline="").read()

    def test_the_card_is_in_the_hq_detail(self):
        i = self.html.index("function hqDetailHTML(")
        j = self.html.index("\nfunction ", i + 10)
        block = self.html[i:j]
        self.assertIn("本回合是否已移动", block)
        self.assertIn("setHqMoved(", block)

    def test_both_states_are_offered(self):
        for text in ('L("未移动")', 'L("已移动")'):
            self.assertIn(text, self.html, "缺状态文案：%s" % text)

    def test_the_card_only_shows_in_battle(self):
        """不在战斗里这个标志没有意义（回合开始游戏自己会复位）⇒ 不显示。"""
        i = self.html.index("const movedCard =")
        j = self.html.index(";", i)
        block = self.html[i:j]
        self.assertIn("inBattle", block,
                      "卡片没有按「是否在战斗」过滤 ⇒ 战斗外也显示")
        # 过滤依据必须真的是 VIEW.in_battle（服务端给的能力位）
        k = self.html.index("const inBattle = !!(VIEW&&VIEW.in_battle);")
        self.assertIn("VIEW.in_battle", self.html[k:k + 120],
                      "过滤用的不是 VIEW.in_battle ⇒ 战斗外会显示这张卡")

    def test_the_change_goes_through_the_hq_field_channel(self):
        i = self.html.index("function setHqMoved(")
        block = self.html[i:i + 900]
        self.assertIn('field:"moved"', block)
        self.assertIn('hqKey(id,"moved")', block)

    def test_both_sides_can_be_toggled(self):
        """用户拍板：分不清我方敌方就**都开放**⇒ 界面不做阵营判定。"""
        i = self.html.index("function setHqMoved(")
        block = self.html[i:i + 900]
        for bad in ("faction", "player_faction", "h.faction"):
            self.assertNotIn(bad, block,
                             "出现了阵营判定 %r ⇒ 与「两方都开放」的口径不符" % bad)


class I18nTest(unittest.TestCase):
    """词表同步（中文键 + 英文译文 + 占位符对齐）。"""

    @classmethod
    def setUpClass(cls):
        cls.table = json.loads(
            io.open(os.path.join(WEB, "i18n.json"),
                    encoding="utf-8", newline="").read())

    def test_the_new_ui_strings_exist(self):
        for text in ("本回合是否已移动", "未移动", "已移动", "两态",
                     "已移动 = 本回合不能再移动；回合开始游戏会复位",
                     "总部 {0} 本回合是否已移动"):
            self.assertIn(text, self.table["ui"], "ui 词表缺：%s" % text)

    def test_the_core_messages_exist(self):
        for text in ("总部 {hq_id} 的本回合是否已移动（moved）必须是 True / False（布尔），收到 {value}",
                     "总部 {hq_id} 的本回合是否已移动（moved）：{old_cn} → {new_cn}"):
            self.assertIn(text, self.table["errors"], "errors 词表缺：%s" % text)

    def test_the_placeholders_match(self):
        import re
        ph = re.compile(r"\{([^{}]*)\}")
        for section in ("ui", "errors"):
            for zh, en in self.table[section].items():
                self.assertEqual(ph.findall(zh), ph.findall(en),
                                 "%s 段的占位符对不上：%r" % (section, zh[:80]))


HARNESS_JS = r"""
var VIEW = {hqs:[{id:5, moved:false}], in_battle:true};
var SEL = {hqs:5};
var PENDING = [];
var QUEUED = [];
function L(zh){ return zh; }
function L2(key){
  let s = key;
  const args = Array.prototype.slice.call(arguments, 1);
  args.forEach(function(a, i){ s = s.split("{" + i + "}").join(a); });
  return s;
}
function hqKey(id, field){ return "hq_field:" + id + ":" + field; }
function pendingVal(kind, key, def){
  for(const p of PENDING){ if(p.kind===kind && p.key===key) return p.value; }
  return def;
}
function dropPendingKind(kind, key){
  const i = PENDING.findIndex(x=>x.kind===kind && x.key===key);
  if(i>=0) PENDING.splice(i,1);
}
function queueEdit(kind, key, params, base, value, label){
  /* ⚠️ 与真实实现同语义：值等于原值就**撤掉**这条待应用 */
  if(value === base){ dropPendingKind(kind, key); return; }
  QUEUED.push({kind:kind, key:key, params:params, base:base, value:value, label:label});
}
function refreshHqLocal(id, full){}
"""


@unittest.skipUnless(shutil.which("node") is not None, "本机没有 node")
class SetHqMovedBehaviourTest(unittest.TestCase):
    """⑤ node 真跑。"""

    def _run(self, steps, src=0):
        tmp = Path(tempfile.mkdtemp(prefix="u193_js_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        html = io.open(os.path.join(WEB, "index.html"),
                       encoding="utf-8", newline="").read()
        i = html.index("function setHqMoved(")
        j = html.index("\nfunction ", i + 10)
        fn = html[i:j]
        js = HARNESS_JS + "\n" + fn + "\n" + steps
        script = tmp / "t.js"
        script.write_text(js, encoding="utf-8")
        out = subprocess.run(["node", str(script)], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(0, out.returncode, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_toggling_queues_the_hq_field_edit(self):
        got = self._run(
            "setHqMoved(5, true);"
            "console.log(JSON.stringify(QUEUED));")
        self.assertEqual(1, len(got))
        q = got[0]
        self.assertEqual("hq_field", q["kind"])
        self.assertEqual("hq_field:5:moved", q["key"])
        self.assertEqual({"hq_id": 5, "field": "moved", "value": True}, q["params"])
        self.assertIs(False, q["base"], "base 必须是**存档原值**")
        self.assertIs(True, q["value"])

    def test_toggling_back_to_the_original_value_queues_nothing(self):
        """`queueEdit` 的约定：值等于原值就撤掉这条待应用
        ⇒ 开关拨回原状时不该留下待应用。"""
        got = self._run(
            "setHqMoved(5, false);"
            "console.log(JSON.stringify(QUEUED));")
        self.assertEqual([], got, "拨回原值还排了一条待应用")


if __name__ == "__main__":
    unittest.main()
