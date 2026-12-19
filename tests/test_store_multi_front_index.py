# -*- coding: utf-8 -*-
"""商店多战线：前端 `index` 必须是**该 (战线, 子商店) 列表内**的下标。

**症状**（v1.7.0 社区反馈）：巴巴罗萨行动南部战区（south）改前几条德国库存 ⇒
实际改成了该战线最后几条其他国家的库存；改最后几条 ⇒ 报
「战线 south 的 store 没有第 xx 条商品」。

**根因**：`projectedStore()` 把 `VIEW.store`（`container.py` 按 `store.yml`
顶层键序把 `{战线: {子商店: [...]}}` 拍平成的数组）的**数组下标**当作
`index`，而后端 `_store_set` / `_store_remove` 按 `store[front][sub][index]`
（**列表内**下标）解释 ⇒ 排在前面的战线占了多少条，后面的战线整体偏移多少条
（巴巴罗萨：north 10 条在前 ⇒ south 偏移 10）。

**这个测试怎么验的**（不手抄判定逻辑）：

* Node 跑 `index.html` 里**真的** `projectedStore` / `pageStore` /
  `bindNumIn` / `queueEdit` / `setPending` / `storeRemove`（假 DOM 收集真实
  回调 ⇒ 断言界面**真正发出**的 `params.index` / `key`）；
* 端到端：把前端算出的下标原样交给真实核心库 `server.api_commit`
  ⇒ 读回 `store.yml` 核验改的到底是哪几条。
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_SRC = os.path.join(REPO, "src")
if REPO_SRC not in sys.path:
    sys.path.insert(0, REPO_SRC)

from save_modifier_web import server  # noqa: E402

from ._fixtures import dump, make_save  # noqa: E402

HTML = os.path.join(REPO_SRC, "save_modifier_web", "web", "index.html")

#: 两战线夹具：north 排在 south 前面（store.yml 的键序），
#: south 前两条是德国、后三条是其他国家（对齐社区反馈的形态）。
NORTH = [
    {"spec": "ger_arty_40", "nationality": "german", "price": 8, "quantity": 3},
    {"equipment": "infantry", "nationality": "german", "price": 5, "quantity": 10},
    {"equipment": "armor", "nationality": "german", "price": 12, "quantity": 6},
]
SOUTH = [
    {"equipment": "infantry", "nationality": "german", "price": 5, "quantity": 20},
    {"spec": "ger_arty_40", "nationality": "german", "price": 8, "quantity": 4},
    {"equipment": "infantry", "nationality": "romanian", "price": 4, "quantity": 15},
    {"equipment": "armor", "nationality": "hungarian", "price": 9, "quantity": 7},
    {"equipment": "infantry", "nationality": "italian", "price": 3, "quantity": 11},
]
STORE_YAML = {
    "north": {"store": NORTH, "elite_store": None},
    "south": {"store": SOUTH, "elite_store": None},
}

#: 需要**真跑**的函数（其余 `function 名(` 自动抽成桩）
REAL = [
    "projectedStore", "pageStore", "L", "L2",
    "setPending", "pendingVal", "dropPendingKind", "dropPendingByKey",
    "patchPendingParams", "queueEdit", "bindNumIn", "storeKey",
    "storeRemove", "storeAddEquip", "storeAddSpec", "paintPending",
]

#: 需要**特别桩**的（默认 body 为空；桩 body 的第一个形参统一改名成 `a`）
STUBS = {
    "esc": "return String(a==null?'':a);",
    "jsq": "return String(a==null?'':a);",
    "natCn": "return a;",
    "specCn": "return a;",
    "hqEquipCn": "return a;",
    "flagCn": "return a;",
    "storeEntryCn": "return a.spec||a.equipment||'?';",
    "imgTag": "return '';",
    "bindModalSpin": "",
    "bindSpickSearch": "",
    "closeModal": "",
    "openModal": "",
    "show": "",
    "pendingEdits": "return [];",
    "refreshHqLocal": "",
    "pendingAddOf": "return null;",
    "pendingRemoveOf": "return null;",
    "pickStoreFront": "",
    "pickStoreSub": "",
    "storeSet": "",
    "openStoreAddModal": "",
    "storeAddMode": "",
    "storeAddConfirm": "",
    "spickMatch": "return true;",
    "spickToggleAll": "",
    "spickClearSearch": "",
}

HARNESS_JS = r"""
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const input = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));

function grab(name) {
  const i = html.indexOf('function ' + name + '(');
  if (i < 0) return null;
  let depth = 0, started = false, j = i;
  for (; j < html.length; j++) {
    const c = html[j];
    if (c === '{') { depth++; started = true; }
    else if (c === '}') { depth--; if (started && depth === 0) { j++; break; } }
  }
  return html.slice(i, j);
}

const REAL = __REAL__;
const STUBS = __STUBS__;
const names = new Set();
const re = /function\s+([A-Za-z_$][\w$]*)\s*\(/g;
let m;
while ((m = re.exec(html)) !== null) names.add(m[1]);

const parts = [];
for (const n of names) {
  if (REAL.indexOf(n) >= 0) continue;
  const body = Object.prototype.hasOwnProperty.call(STUBS, n) ? STUBS[n] : '';
  const decl = html.match(new RegExp('function\\s+' + n + '\\s*\\(([^)]*)\\)'));
  let params = '';
  if (decl && decl[1].trim()) {
    const ps = decl[1].split(',').map(s => s.trim());
    if (ps.length) ps[0] = 'a';
    params = ps.join(', ');
  }
  parts.push('function ' + n + '(' + params + '){' + body + '}');
}
for (const n of REAL) {
  const src = grab(n);
  if (!src) throw new Error('找不到函数 ' + n);
  parts.push(src);
}

const code = 'const VIEW = VIEW_; const PENDING = PENDING_; const SEL = SEL_;'
  + ' const CATALOG = CATALOG_; const LANG = "chi"; const I18N = {};'
  + ' const specTex = function(t){ return ""; };'
  + ' const __els = {};'
  + ' function __el(id){ if(!__els[id]) __els[id] = {id: id, value: "",'
  + ' textContent: "", title: "", disabled: false, handlers: {},'
  + ' classList: {toggle: function(){}},'
  + ' addEventListener: function(t, fn){ this.handlers[t] = fn; },'
  + ' blur: function(){}}; return __els[id]; }'
  + ' const document = {getElementById: function(id){ return __el(id); }};\n'
  + parts.join('\n') + '\n'
  + 'const rows = projectedStore().map(function(r){return {front: r.e.front, sub: r.e.sub, index: r.index, key: r.e.spec || r.e.equipment, nat: r.e.nationality, isnew: !!r._new};});\n'
  + 'const w = {innerHTML: ""}; pageStore(w);\n'
  + 'const actions = input.actions || [];\n'
  + 'const __callMap = {storeRemove: storeRemove, setPending: setPending,'
  + ' storeAddEquip: storeAddEquip, storeAddSpec: storeAddSpec};\n'
  + 'actions.forEach(function(a){\n'
  + '  if(a.type === "input"){\n'
  + '    const el = document.getElementById(a.id);\n'
  + '    el.value = a.value;\n'
  + '    if(el.handlers.input) el.handlers.input();\n'
  + '  } else if(a.type === "call"){\n'
  + '    __callMap[a.fn].apply(null, a.args || []);\n'
  + '  }\n'
  + '});\n'
  + 'const afterRows = projectedStore().map(function(r){return {front: r.e.front, sub: r.e.sub, index: r.index, key: r.e.spec || r.e.equipment, nat: r.e.nationality, isnew: !!r._new};});\n'
  + 'return {rows: rows, afterRows: afterRows, html: w.innerHTML,'
  + ' pending: PENDING, front: SEL.storeFront, sub: SEL.storeSub};';
const fn = new Function('VIEW_', 'PENDING_', 'SEL_', 'CATALOG_', 'input', code);
const out = fn(input.view, input.pending || [],
  input.sel || {storeFront: null, storeSub: null}, null, input);
console.log(JSON.stringify(out));
"""


def _node_available():
    return shutil.which("node") is not None


def _project(view, pending=None, sel=None, actions=None):
    """跑 index.html 里真的前端函数，返回 {rows, afterRows, html, pending, ...}。"""
    tmp = tempfile.mkdtemp(prefix="uoc2_mfront_js_")
    try:
        js = os.path.join(tmp, "h.js")
        inp = os.path.join(tmp, "in.json")
        src = HARNESS_JS.replace("__REAL__", json.dumps(REAL)).replace(
            "__STUBS__", json.dumps(STUBS))
        with io.open(js, "w", encoding="utf-8", newline="") as f:
            f.write(src)
        with io.open(inp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps({"view": view,
                                "pending": pending or [],
                                "sel": sel or {},
                                "actions": actions or []}))
        r = subprocess.run(["node", js, HTML, inp], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise AssertionError("node 跑失败：%s" % r.stderr[:800])
        return json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class _TwoFrontBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="uoc2_mfront_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for key, val in (("UOC2_APPDATA", str(self.tmp)),
                         ("UOC2_BAK_DIR", str(self.tmp / "bak"))):
            old = os.environ.get(key)
            os.environ[key] = val
            self.addCleanup(self._restore_env, key, old)
        self.save_path = make_save(
            self.tmp / "s.yusg",
            extra_entries={"store.yml": dump(STORE_YAML)})
        self.view = server.api_view(str(self.save_path))

    @staticmethod
    def _restore_env(key, old):
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old

    def _root_store(self):
        with zipfile.ZipFile(str(self.save_path)) as zf:
            return yaml.safe_load(zf.read("store.yml"))


class MultiFrontFrontendIndexTest(_TwoFrontBase):
    """前端投影 / 渲染 / 真正送出的 params = 列表内下标，不随前面战线偏移。"""

    def test_view_store_is_flat_with_north_first(self):
        """前置确认：view.store 是把两战线拍平的数组，north 排在 south 前面。"""
        fronts = []
        for e in self.view.get("store") or []:
            if e["front"] not in fronts:
                fronts.append(e["front"])
        self.assertEqual(["north", "south"], fronts)
        self.assertEqual(len(NORTH) + len(SOUTH),
                         len(self.view.get("store") or []))

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_projected_index_is_per_front_sub(self):
        got = _project(self.view, sel={"storeFront": "south", "storeSub": "store"})
        rows = got["rows"]
        north_idx = [r["index"] for r in rows
                     if r["front"] == "north" and r["sub"] == "store"]
        south_idx = [r["index"] for r in rows
                     if r["front"] == "south" and r["sub"] == "store"]
        self.assertEqual(list(range(len(NORTH))), north_idx)
        self.assertEqual(list(range(len(SOUTH))), south_idx,
                         "south 的 index 必须是它自己列表内的下标（0 起），"
                         "不能带 north 的偏移")

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_rendered_south_rows_point_at_their_own_index(self):
        got = _project(self.view, sel={"storeFront": "south", "storeSub": "store"})
        html = got["html"]
        want = [str(i) for i in range(len(SOUTH))]
        self.assertEqual(want,
                         re.findall(r"storeRemove\('south','store',(-?\d+)\)", html),
                         "下架按钮的参数必须正好是 0..%d（不能带 north 的偏移）"
                         % (len(SOUTH) - 1))
        self.assertEqual(want,
                         re.findall(r'id="st_q_south_store_(-?\d+)"', html))
        self.assertEqual(want,
                         re.findall(r'id="st_p_south_store_(-?\d+)"', html))

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_real_bindings_emit_list_local_index(self):
        """真 pageStore + 真 bindNumIn/queueEdit/setPending：
        界面真正送出的 `params.index` / key 必须是列表内下标。"""
        got = _project(
            self.view, sel={"storeFront": "south", "storeSub": "store"},
            actions=[
                {"type": "input", "id": "st_q_south_store_0", "value": "77"},
                {"type": "input", "id": "st_p_south_store_1", "value": "99"},
                {"type": "input", "id": "st_q_south_store_4", "value": "55"},
            ])
        pend = {p["key"]: p for p in got["pending"]}
        self.assertEqual(3, len(pend), sorted(pend))
        q0 = pend["store_set:south:store:0:quantity"]
        self.assertEqual("store_set", q0["kind"])
        self.assertEqual({"front": "south", "sub": "store", "index": 0,
                          "field": "quantity", "value": 77}, q0["params"])
        self.assertEqual({"front": "south", "sub": "store", "index": 1,
                          "field": "price", "value": 99},
                         pend["store_set:south:store:1:price"]["params"])
        self.assertEqual({"front": "south", "sub": "store", "index": 4,
                          "field": "quantity", "value": 55},
                         pend["store_set:south:store:4:quantity"]["params"],
                         "最后一条必须发列表内下标 4（旧前端会发扁平 7）")

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_store_remove_uses_the_rendered_index(self):
        """从渲染出按钮的参数 → 真 storeRemove → 待应用的 params / key。"""
        got = _project(self.view, sel={"storeFront": "south", "storeSub": "store"})
        found = re.findall(r"storeRemove\('south','store',(-?\d+)\)", got["html"])
        self.assertEqual([str(i) for i in range(len(SOUTH))], found)
        last = int(found[-1])
        got2 = _project(
            self.view, sel={"storeFront": "south", "storeSub": "store"},
            actions=[{"type": "call", "fn": "storeRemove",
                      "args": ["south", "store", last]}])
        self.assertEqual(1, len(got2["pending"]))
        p = got2["pending"][0]
        self.assertEqual("store_remove:south:store:%d" % last, p["key"])
        self.assertEqual({"front": "south", "sub": "store", "index": last},
                         p["params"])
        self.assertEqual(len(SOUTH) - 1, last)

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_pending_add_uses_negative_index_and_drops_by_key(self):
        """待上架行走负数下标；改它只改 store_add 的 entry，下架它只撤 store_add。"""
        key = "store_add:south:store:armor:italian"
        pending = [{"kind": "store_add", "key": key,
                    "params": {"front": "south", "sub": "store",
                               "entry": {"equipment": "armor",
                                         "nationality": "italian",
                                         "price": 10, "quantity": 1}},
                    "label": "上架 armor（south/store）"}]
        got = _project(self.view, pending=pending,
                       sel={"storeFront": "south", "storeSub": "store"})
        south = [r for r in got["rows"] if r["front"] == "south"]
        self.assertEqual(list(range(len(SOUTH))) + [-1],
                         [r["index"] for r in south])
        self.assertTrue(south[-1]["isnew"])
        self.assertIn('id="st_q_south_store_-1"', got["html"])
        self.assertIn("storeRemove('south','store',-1)", got["html"])

        got2 = _project(self.view, pending=pending,
                        sel={"storeFront": "south", "storeSub": "store"},
                        actions=[{"type": "input", "id": "st_q_south_store_-1",
                                  "value": "66"}])
        self.assertEqual(1, len(got2["pending"]))
        p = got2["pending"][0]
        self.assertEqual("store_add", p["kind"])
        self.assertEqual(key, p["key"])
        self.assertEqual(66, p["params"]["entry"]["quantity"],
                         "改待上架行应改 store_add 的 entry（不发负下标 store_set）")

        got3 = _project(self.view, pending=pending,
                        sel={"storeFront": "south", "storeSub": "store"},
                        actions=[{"type": "call", "fn": "storeRemove",
                                  "args": ["south", "store", -1]}])
        self.assertEqual([], got3["pending"],
                         "下架待上架行 = 撤掉那条 store_add，不产生 store_remove")

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_pending_remove_matches_only_its_own_front(self):
        """待下架按 (front, sub, index) 匹配：删 north 第 0 条不能把 south 第 0 条删了。"""
        pending = [{"kind": "store_remove",
                    "params": {"front": "north", "sub": "store", "index": 0}}]
        got = _project(self.view, pending=pending,
                       sel={"storeFront": "south", "storeSub": "store"})
        north = [(r["index"], r["key"]) for r in got["rows"]
                 if r["front"] == "north"]
        south = [(r["index"], r["key"]) for r in got["rows"]
                 if r["front"] == "south"]
        self.assertEqual([(1, "infantry"), (2, "armor")], north)
        self.assertEqual([(i, e.get("spec") or e.get("equipment"))
                          for i, e in enumerate(SOUTH)], south)

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_pending_remove_of_south_row_keeps_other_rows_intact(self):
        pending = [{"kind": "store_remove",
                    "params": {"front": "south", "sub": "store", "index": 2}}]
        got = _project(self.view, pending=pending,
                       sel={"storeFront": "south", "storeSub": "store"})
        south = [r for r in got["rows"] if r["front"] == "south"]
        self.assertEqual([0, 1, 3, 4], [r["index"] for r in south],
                         "下架只去掉那一条，剩余行仍保持原列表下标（后端先改后删）")
        self.assertEqual(["infantry", "ger_arty_40", "armor", "infantry"],
                         [r["key"] for r in south])
        self.assertIn("storeRemove('south','store',3)", got["html"])
        self.assertNotIn("storeRemove('south','store',2)", got["html"])


#: 同一战线同时有普通商店与精英商店（且 view 里交错出现）
DUAL_SUB_VIEW = {
    "store": [
        {"front": "north", "sub": "store", "equipment": "infantry",
         "nationality": "german", "price": 5, "quantity": 10},
        {"front": "north", "sub": "store", "equipment": "armor",
         "nationality": "german", "price": 12, "quantity": 6},
        {"front": "north", "sub": "elite_store", "equipment": "armor",
         "nationality": "german", "price": 20, "quantity": 2},
        {"front": "south", "sub": "store", "spec": "ger_arty_40",
         "nationality": "german", "price": 8, "quantity": 4},
        {"front": "north", "sub": "elite_store", "equipment": "infantry",
         "nationality": "german", "price": 15, "quantity": 3},
        {"front": "south", "sub": "elite_store", "equipment": "armor",
         "nationality": "romanian", "price": 9, "quantity": 1},
        {"front": "south", "sub": "store", "equipment": "infantry",
         "nationality": "romanian", "price": 4, "quantity": 15},
    ],
    "store_structure": {
        "north": ["store", "elite_store"],
        "south": ["store", "elite_store"],
    },
    "front_names": {"north": "北部", "south": "南部"},
}


class DualSubStoreIndexTest(unittest.TestCase):
    """同一战线两个子商店：各自从 0 计数，互不串。"""

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_each_sub_store_counts_from_zero(self):
        got = _project(DUAL_SUB_VIEW, sel={"storeFront": "north",
                                           "storeSub": "elite_store"})
        idx = {}
        for r in got["rows"]:
            idx.setdefault((r["front"], r["sub"]), []).append(r["index"])
        self.assertEqual(
            {("north", "store"): [0, 1],
             ("north", "elite_store"): [0, 1],
             ("south", "store"): [0, 1],
             ("south", "elite_store"): [0]},
            idx)
        html = got["html"]
        self.assertIn("storeRemove('north','elite_store',0)", html)
        self.assertIn("storeRemove('north','elite_store',1)", html)
        self.assertNotIn("storeRemove('north','elite_store',2)", html)

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_elite_store_binding_uses_its_own_index(self):
        got = _project(
            DUAL_SUB_VIEW, sel={"storeFront": "north", "storeSub": "elite_store"},
            actions=[{"type": "input", "id": "st_q_north_elite_store_1",
                      "value": "33"}])
        self.assertEqual(1, len(got["pending"]))
        p = got["pending"][0]
        self.assertEqual("store_set:north:elite_store:1:quantity", p["key"])
        self.assertEqual({"front": "north", "sub": "elite_store", "index": 1,
                          "field": "quantity", "value": 33}, p["params"])


class GroupKeyRobustnessTest(unittest.TestCase):
    """分组键不能因字符串拼接把 `null` 与字面量 `"null"` 归成同一组。"""

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_null_front_and_literal_null_front_stay_separate(self):
        view = {
            "store": [
                {"front": None, "sub": "store", "equipment": "infantry",
                 "nationality": "us", "price": 1, "quantity": 1},
                {"front": None, "sub": "store", "equipment": "armor",
                 "nationality": "us", "price": 1, "quantity": 1},
                {"front": "null", "sub": "store", "equipment": "infantry",
                 "nationality": "us", "price": 1, "quantity": 1},
            ],
            "store_structure": {"null": ["store"]},
            "front_names": {},
        }
        got = _project(view, sel={"storeFront": "null", "storeSub": "store"})
        none_idx = [r["index"] for r in got["rows"] if r["front"] is None]
        str_idx = [r["index"] for r in got["rows"] if r["front"] == "null"]
        self.assertEqual([0, 1], none_idx)
        self.assertEqual([0], str_idx,
                         "front=null 与字符串 'null' 不许归成同一组")


class MultiFrontEndToEndTest(_TwoFrontBase):
    """前端下标 → 真实核心库：改的必须正是界面上那几条。"""

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_editing_german_south_rows_changes_those_rows_only(self):
        got = _project(self.view, sel={"storeFront": "south", "storeSub": "store"})
        south_rows = [r for r in got["rows"]
                      if r["front"] == "south" and r["sub"] == "store"]
        german = [r for r in south_rows if r["nat"] == "german"]
        self.assertEqual(2, len(german))
        edits = [{"kind": "store_set",
                  "params": {"front": "south", "sub": "store",
                             "index": r["index"],
                             "field": "quantity", "value": 77}}
                 for r in german]
        res = server.api_commit({"save_id": str(self.save_path), "edits": edits})
        self.assertTrue(res["ok"], res.get("errors"))

        store = self._root_store()
        south = store["south"]["store"]
        self.assertEqual(len(SOUTH), len(south))
        for i, (before, row) in enumerate(zip(SOUTH, south)):
            want = 77 if before["nationality"] == "german" else before["quantity"]
            self.assertEqual(
                want, row["quantity"],
                "south 第 %d 条（%s/%s）库存应变成 %d，实得 %r"
                % (i, row.get("equipment") or row.get("spec"),
                   row.get("nationality"), want, row.get("quantity")))
        self.assertEqual(NORTH, store["north"]["store"],
                         "north 的库存不许被 south 的修改碰到")

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_removing_the_last_south_row_does_not_error(self):
        """复现的报错面：旧前端对 south 最后一条发的是越界下标
        （len(NORTH) + len(SOUTH) - 1 ≥ len(SOUTH)）⇒ 报「没有第 N 条商品」。"""
        got = _project(self.view, sel={"storeFront": "south", "storeSub": "store"})
        south_rows = [r for r in got["rows"] if r["front"] == "south"]
        last = south_rows[-1]
        res = server.api_commit({"save_id": str(self.save_path), "edits": [
            {"kind": "store_remove",
             "params": {"front": "south", "sub": "store",
                        "index": last["index"]}},
        ]})
        self.assertTrue(res["ok"], res.get("errors"))
        store = self._root_store()
        self.assertEqual(len(SOUTH) - 1, len(store["south"]["store"]))
        self.assertNotIn("italian",
                         [e.get("nationality") for e in store["south"]["store"]])
        self.assertEqual(NORTH, store["north"]["store"])


if __name__ == "__main__":
    unittest.main()
