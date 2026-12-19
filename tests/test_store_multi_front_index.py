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

* Node 跑 `index.html` 里**真的** `projectedStore` / `pageStore`
  （喂合成存档经真实 `server.api_view` 得到的 view）；
* 端到端：把前端算出的下标原样交给真实核心库 `server.api_commit`
  ⇒ 读回 `store.yml` 核验改的到底是哪几条。
"""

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
REAL = ["projectedStore", "pageStore", "L", "L2"]

#: 需要**特别桩**的（默认 body 为空；桩 body 的第一个形参统一改名成 `a`）
STUBS = {
    "esc": "return String(a==null?'':a);",
    "jsq": "return String(a==null?'':a);",
    "natCn": "return a;",
    "specCn": "return a;",
    "hqEquipCn": "return a;",
    "flagCn": "return a;",
    "pendingVal": "return cur;",
    "storeEntryCn": "return a.spec||a.equipment||'?';",
    "storeKey": "return '';",
    "imgTag": "return '';",
    "bindNumIn": "",
    "bindModalSpin": "",
    "bindSpickSearch": "",
    "closeModal": "",
    "openModal": "",
    "show": "",
    "queueEdit": "",
    "setPending": "",
    "pendingEdits": "return [];",
    "paintPending": "",
    "refreshHqLocal": "",
    "pendingAddOf": "return null;",
    "dropPendingByKey": "",
    "patchPendingParams": "",
    "pendingRemoveOf": "return null;",
    "pickStoreFront": "",
    "pickStoreSub": "",
    "storeSet": "",
    "storeRemove": "",
    "storeAddSpec": "",
    "storeAddEquip": "",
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
  + ' const document = {getElementById: function(){ return null; }};\n'
  + parts.join('\n') + '\n'
  + 'const rows = projectedStore().map(function(r){return {front: r.e.front, sub: r.e.sub, index: r.index, key: r.e.spec || r.e.equipment, nat: r.e.nationality, isnew: !!r._new};});\n'
  + 'const w = {innerHTML: ""}; pageStore(w);\n'
  + 'return {rows: rows, html: w.innerHTML, front: SEL.storeFront, sub: SEL.storeSub};';
const fn = new Function('VIEW_', 'PENDING_', 'SEL_', 'CATALOG_', code);
const out = fn(input.view, input.pending || [],
  input.sel || {storeFront: null, storeSub: null}, null);
console.log(JSON.stringify(out));
"""


def _node_available():
    return shutil.which("node") is not None


def _project(view, pending=None, sel=None):
    """跑 index.html 里真的 projectedStore / pageStore，返回 {rows, html, ...}。"""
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
                                "sel": sel or {}}))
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
    """前端投影 / 渲染出的下标 = 列表内下标，不随前面战线的条数偏移。"""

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
        for i in range(len(SOUTH)):
            self.assertIn("storeRemove('south','store',%d)" % i, html)
            self.assertIn('id="st_q_south_store_%d"' % i, html)
            self.assertIn('id="st_p_south_store_%d"' % i, html)
        # 偏移后的扁平下标（north 条数 + south 条数）不许出现在行操作里
        flat = len(NORTH) + len(SOUTH)
        self.assertNotIn("storeRemove('south','store',%d)" % flat, html)
        self.assertNotIn('id="st_q_south_store_%d"' % flat, html)
        self.assertNotIn('id="st_p_south_store_%d"' % flat, html)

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
