# -*- coding: utf-8 -*-
"""上架新商品弹窗的「已有 N」判重提示（`storeAddItems`）。

**既有 bug**：`storeAddItems` 里 `have = projectedStore().filter(...)` 是投影行
`{e, index, ...}`，而 `specPickItems`（`e.spec`）与兵种判重（`e.equipment` /
`e.nationality`）直接读包装对象 ⇒ 恒匹配不到 ⇒「已有 N」角标永远不显示。
修法：`have` 先 `.map(r=>r.e)` 取回真条目；判重范围仍限定在当前 (战线, 子商店)。

**怎么验的**：Node 跑 `index.html` 里真的 `storeAddItems` / `specPickItems` /
`projectedStore`，喂两战线 view（north 有 armor，south 有 ger_arty_40 与
infantry），断言本战线同款显示「已有 1」，另一战线的同款不会串进来。
"""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = os.path.join(REPO, "src", "save_modifier_web", "web", "index.html")

VIEW = {
    "store": [
        {"front": "north", "sub": "store", "equipment": "armor",
         "nationality": "german", "price": 12, "quantity": 6},
        {"front": "south", "sub": "store", "spec": "ger_arty_40",
         "nationality": "german", "price": 8, "quantity": 4},
        {"front": "south", "sub": "store", "equipment": "infantry",
         "nationality": "german", "price": 5, "quantity": 20},
    ],
    "store_structure": {"north": ["store"], "south": ["store"]},
    "front_names": {"north": "北部", "south": "南部"},
}
PICK = {
    "store_universe": {"equipment": ["infantry", "armor"],
                       "nationality": ["german", "romanian"]},
    "campaign_pool": ["ger_arty_40", "us_para_42"],
}
SEL = {"storeFront": "south", "storeSub": "store"}

REAL = ["projectedStore", "storeAddItems", "specPickItems", "L"]

STUBS = {
    "esc": "return String(a==null?'':a);",
    "jsq": "return String(a==null?'':a);",
    "natCn": "return a;",
    "specCn": "return a;",
    "hqEquipCn": "return a;",
    "playerSpecs": "return ['ger_arty_40', 'us_para_42'];",
    "allSpecTypes": "return [];",
    "specNotUsableText": "return '';",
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

const code = 'const VIEW = VIEW_; const PENDING = []; const SEL = SEL_;'
  + ' const PICK = PICK_; const MODAL = {all: false};'
  + ' const CATALOG = null; const LANG = "chi"; const I18N = {};'
  + ' const specTex = function(t){ return ""; };\n'
  + parts.join('\n') + '\n'
  + 'return storeAddItems();';
const fn = new Function('VIEW_', 'SEL_', 'PICK_', code);
console.log(JSON.stringify(fn(input.view, input.sel, input.pick)));
"""


def _node_available():
    return shutil.which("node") is not None


def _items():
    tmp = tempfile.mkdtemp(prefix="uoc2_sadup_js_")
    try:
        js = os.path.join(tmp, "h.js")
        inp = os.path.join(tmp, "in.json")
        src = HARNESS_JS.replace("__REAL__", json.dumps(REAL)).replace(
            "__STUBS__", json.dumps(STUBS))
        with io.open(js, "w", encoding="utf-8", newline="") as f:
            f.write(src)
        with io.open(inp, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps({"view": VIEW, "sel": SEL, "pick": PICK}))
        r = subprocess.run(["node", js, HTML, inp], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise AssertionError("node 跑失败：%s" % r.stderr[:800])
        return json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class StoreAddDupUiTest(unittest.TestCase):
    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_existing_spec_shows_dup_count(self):
        it = _items()
        spec = next(x for x in it["specs"] if x["id"] == "ger_arty_40")
        self.assertEqual("已有 1", spec["dup"],
                         "south 已有 ger_arty_40 ⇒ 上架弹窗应提示「已有 1」")
        other = next(x for x in it["specs"] if x["id"] == "us_para_42")
        self.assertEqual("", other["dup"])

    @unittest.skipUnless(_node_available(), "本机没有 node")
    def test_existing_equipment_shows_dup_count_only_in_this_front(self):
        it = _items()
        eq = {x["id"]: x for x in it["equips"]}
        self.assertEqual("已有 1", eq["infantry@german"]["dup"])
        self.assertEqual("", eq["armor@german"]["dup"],
                         "armor 只在 north ⇒ 不能算进 south 的弹窗")
        self.assertEqual("", eq["infantry@romanian"]["dup"])


if __name__ == "__main__":
    unittest.main()
