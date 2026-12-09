# -*- coding: utf-8 -*-
"""界面**全盘巡检**（U111）—— 在真浏览器里把每个页面、每个交互走一遍，
把**控制台异常**全抓出来。

**为什么需要它**（这批 bug 的教训）：

> **JS 的异常是静默的** —— 事件处理函数抛了异常，界面不报错、只是不响应。
> U108（`theaterFieldCn` 当函数调）、U110（注释没闭合 ⇒ `setUnitEntr` 不存在、
> 遍历活的 HTMLCollection）都是这一类：自动化测试测不出来，静态扫也难扫全，
> 只能**在真浏览器里把界面走一遍**。

**用法**（要**系统 Python**，随包 python 没有 pip、装不了 websocket-client）：

```bat
:: ① 起服务（隔离的 appdata，别碰玩家的真存档）
::    （路径**相对仓库**⇒ 换台机器也能跑；中间文件都在 .scratch/ 里）
set UOC2_APPDATA=%CD%\\.scratch\\appdata\\.uoc2
python\\python.exe -u -m save_modifier_web.server --serve --no-window --no-browser

:: ② 跑巡检（另开一个窗口）
python tools\\ui_audit.py http://127.0.0.1:<端口>/?t=<token> 9401
```

**退出码**：0 = 没有异常；1 = 有异常（打印每一条）。

**中间文件在哪**：浏览器的独立 profile 固定在 `<仓库>\\.scratch\\ui_audit_profile`
（**复用**；要全新的先删掉它再跑）、隔离 appdata 在 `<仓库>\\.scratch\\appdata`。
⇒ 两处都在 `.scratch/` 下，**会话结束清空**即可（见《开发上下文》§7 工作方式）。

⚠️ 它只走**界面能点到的主流程** —— 覆盖不到的路径要自己加步骤
（脚本里的 `STEPS` 数组就是清单）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

try:
    import websocket
except ImportError:      # pragma: no cover
    print("!! 需要 websocket-client：")
    print("   pip install websocket-client   （随包的 python 没有 pip，")
    print("    用**系统 Python** 跑这个脚本）")
    raise SystemExit(2)

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

#: 仓库根（`tools/` 的上一级）—— 用它推路径，**不写死某台机器的目录**。
REPO_ROOT = Path(__file__).resolve().parent.parent

#: Edge 的**独立 profile**（跟日常浏览隔开）。
#:
#: ⚠️ **固定一个目录反复用**（U172）—— 每次新建一个带随机名的目录，
#:    跑几十次巡检就会堆出**几百 MB 到几 GB** 的垃圾
#:    （实测：131 个 profile 目录 = **4.16 GB**）。
#:    要「全新」状态：**先把这个目录删掉再跑**，**别新建另一个**。
#:
#: ⚠️ 放在仓库的 `.scratch/` 下（已 gitignore、不进包）——
#:    这样换台机器也能跑，而且**回收站删得掉**（工作区外的路径删不掉）。
PROFILE = str(REPO_ROOT / ".scratch" / "ui_audit_profile")

_id = [0]
EVENTS: list = []


def cdp_send(ws, method, params=None):
    _id[0] += 1
    mid = _id[0]
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


def cdp_call(ws, method, params=None, timeout=60):
    """发一条 CDP 命令并等它的响应（其它消息照旧收进 EVENTS）。"""
    mid = cdp_send(ws, method, params or {})
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            raw = json.loads(ws.recv())
        except Exception:
            return None
        if raw.get("id") == mid:
            return raw
        EVENTS.append(raw)
    return None


def cdp_mouse_click(ws, x, y):
    """**真鼠标点击**（Input.dispatchMouseEvent）—— 不是 JS 合成事件。"""
    for kind, extra in (("mouseMoved", {}),
                        ("mousePressed", {"button": "left", "clickCount": 1}),
                        ("mouseReleased", {"button": "left", "clickCount": 1})):
        cdp_call(ws, "Input.dispatchMouseEvent",
                 dict({"type": kind, "x": float(x), "y": float(y)}, **extra),
                 timeout=30)


def cdp_eval(ws, expr, timeout=120):
    mid = cdp_send(ws, "Runtime.evaluate",
                   {"expression": expr, "awaitPromise": True, "returnByValue": True})
    t0 = time.time()
    while time.time() - t0 < timeout:
        ws.settimeout(max(1, timeout - (time.time() - t0)))
        try:
            msg = json.loads(ws.recv())
        except Exception:
            continue
        if msg.get("method") in ("Runtime.exceptionThrown", "Log.entryAdded",
                                 "Runtime.consoleAPICalled"):
            EVENTS.append(msg)
        if msg.get("id") == mid:
            res = msg.get("result", {})
            if "exceptionDetails" in res:
                return {"__error__": str(res["exceptionDetails"])[:400]}
            return res.get("result", {}).get("value")
    return {"__error__": "timeout"}


# 走查脚本（贴进页面里跑）—— 每一步都包了 try/catch，异常会被记进控制台。
WALK = r"""
  (async () => {
    const sleep = ms => new Promise(r=>setTimeout(r,ms));
    const log = [];
    const step = async (name, fn) => {
      try { await fn(); log.push(name + ' ✓'); }
      catch(e){ log.push(name + ' ✗ ' + (e && e.message ? e.message : String(e))); }
      await sleep(250);
    };
    const u = (VIEW.units||[])[0] || (VIEW.units||[])[1];
    const h = (VIEW.hqs||[])[0];

    await step('概览页', async()=>{ PAGE='overview'; show('overview'); await sleep(900); });
    await step('启动页-特别鸣谢', async()=>{
      const t = document.querySelector('#splash .thanks');
      if(!t) throw new Error('启动页没有鸣谢那一行');
      const txt = (t.textContent||'').trim();
      if(!txt.includes('IQ180')) throw new Error('鸣谢行内容不对：' + txt);
      const by = document.querySelector('#splash .by');
      if(!by) throw new Error('启动页没有作者署名');
      /* 位置：作者**下面** */
      if(!(by.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING))
        throw new Error('鸣谢行不在作者署名的下面');
    });
    await step('单位页-渲染', async()=>{ PAGE='units'; show('units'); await sleep(1200); });
    await step('单位页-选单位', async()=>{ if(u) pickUnit(u.id); await sleep(400); });

    /* ⚠️ **管理备份**（玩家实测报过「一条都没有」）——
       概览页能显示备份、但「管理备份」列不出来 ⇒ 两处口径不一致。
       ⚠️ 备份**由巡检的 Python 侧造好**（见 main() 里的 seed_backup）⇒
          这一步只验界面：**必须列出**、**必须能勾选**。 */
    await step('管理备份能列出并勾选', async()=>{
      openBackupManager(); await sleep(800);
      const box = document.querySelector('.bkmanage-list');
      if(!box) throw new Error('管理备份窗口没打开');
      const cbs = box.querySelectorAll('input[data-backup-id]');
      if(!cbs.length) throw new Error('管理备份窗口里一条备份都没有（界面列表为空）');
      cbs[0].click(); await sleep(400);
      if(!box.querySelectorAll('input[data-backup-id]:checked').length)
        throw new Error('备份勾不上（勾了没反应）');
      closeModal(); await sleep(300);
    });

    /* ⚠️ **管理备份**（玩家实测报过「一条都没有」）——
       概览页能显示备份、但「管理备份」列不出来 ⇒ 两处口径不一致。
       这一步：造一份备份 → 打开管理备份 ⇒ **必须列出**、且**能勾选**。 */
    await step('单位页-工事等级', async()=>{ if(u) setUnitEntr(u.id, 1); await sleep(300); });
    await step('单位页-行动力', async()=>{ if(u) setUnitAp(u.id, 2); await sleep(300); });
    await step('单位页-移动力', async()=>{ if(u){ const el=document.getElementById('in_mp_'+u.id);
      if(el){ el.value='5'; el.dispatchEvent(new Event('input',{bubbles:true})); } } await sleep(300); });
    await step('单位页-显示所有特种兵', async()=>{ toggleFullPool(); await sleep(500); });
    /* ⚠️ **U186 回归**：国籍分组的折叠状态**读写用的键必须一致**。
       以前写用字符串键、读用整个对象 ⇒ 查 `SEL.poolOpen['[object Object]']`
       ⇒ 永远折叠 ⇒ **一个都点不开**，而这一步以前只调 `toggleFullPool()`、
       根本不验证 ⇒ 这个 bug 一直没被抓到。 */
    await step('单位页-展开国籍分组', async()=>{
      const heads = document.querySelectorAll('#udetail .grphead');
      if(!heads.length) throw new Error('没有国籍分组（显示所有特种兵 没开？）');
      const before = heads[0].className.indexOf('closed')>=0;
      heads[0].click();
      await sleep(500);
      const after = document.querySelector('#udetail .grphead');
      if(!after) throw new Error('点完国籍分组，详情区没了');
      const opened = after.className.indexOf('closed')<0;
      const body = after.nextElementSibling;
      const vis = body && body.style.display!=='none';
      if(before && !opened) throw new Error('点了国籍分组还是折叠的（折叠状态读写键不一致）');
      if(!vis) throw new Error('国籍分组展开标记对了，但内容仍然隐藏');
      if(after) after.click();          /* 点回去，别把状态留给后面的步骤 */
      await sleep(400);
    });
    /* ⚠️ **候选池搜索框**：真敲字 ⇒ 真过滤 ⇒ 分组自动展开。
       （只看「有搜索框」不够 —— 必须验证**过滤真的发生了**。） */
    await step('单位页-候选池搜索', async()=>{
      const box = document.getElementById('poolq');
      if(!box) throw new Error('候选池里没有搜索框（poolq）');
      const body = document.getElementById('poolbody');
      if(!body) throw new Error('候选池体（poolbody）不见了');
      const before = body.querySelectorAll('.pcell').length;
      if(!before) throw new Error('候选池里一个格子都没有（显示所有特种兵 没开？）');
      const first = Object.keys((CATALOG&&CATALOG.spec_types)||{})[0];
      if(!first) throw new Error('目录里没有特种兵类型');
      box.value = first;
      box.dispatchEvent(new Event('input',{bubbles:true}));
      await sleep(400);
      const after = document.querySelectorAll('#poolbody .pcell').length;
      if(after === 0) throw new Error('搜一个真实存在的 type id 反而一个都没了');
      if(after >= before) throw new Error('搜索后格子数没减少（过滤没生效）');
      /* 搜到的分组必须**展开**（否则搜到了却藏在折叠组里看不见） */
      const hidden = Array.from(document.querySelectorAll('#poolbody .grpbody'))
        .filter(b=>b.style.display==='none').length;
      if(hidden) throw new Error('有搜索词时分组仍是折叠的（搜到了看不见）');
      box.value = '';
      box.dispatchEvent(new Event('input',{bubbles:true}));
      await sleep(400);
      const restored = document.querySelectorAll('#poolbody .pcell').length;
      if(restored < before) throw new Error('清空搜索后格子没回来');
    });
    await step('单位页-隐藏所有特种兵', async()=>{ toggleFullPool(); await sleep(400); });
    await step('单位页-加特种兵', async()=>{
      const pool = unitPoolFor(u); if(!pool || !pool.candidates.length) return;
      addSpec(u.id, pool.candidates[0]); await sleep(400); });
    await step('单位页-卸特种兵', async()=>{
      const specs = projectedSpecs(u); const last = specs[specs.length-1];
      if(last) removeSpec(u.id, last.type, last.idx); await sleep(400); });
    await step('单位页-改名框', async()=>{ if(u) renameUnit(u.id); await sleep(300); });
    /* 补给档位（U190）：真点下拉 ⇒ 进待应用 ⇒ 改回原值 ⇒ 待应用撤掉。 */
    await step('单位页-补给档位', async()=>{
      if(!u) return;
      const sel = document.getElementById('in_supply_'+u.id);
      if(!sel) throw new Error('找不到补给下拉框');
      const key = 'unit_field:'+u.id+':supply';
      const before = sel.value;
      const target = (before==='3') ? '0' : '3';
      sel.value = target;
      sel.dispatchEvent(new Event('change',{bubbles:true}));
      await sleep(400);
      const p = PENDING.find(x=>x.kind==='unit_field' && x.key===key);
      if(!p) throw new Error('改补给没进待应用');
      if(String(p.params.value)!==target) throw new Error('待应用里的补给档位不对');
      sel.value = before;
      sel.dispatchEvent(new Event('change',{bubbles:true}));
      await sleep(400);
      if(PENDING.find(x=>x.kind==='unit_field' && x.key===key))
        throw new Error('改回原值后待应用没撤掉');
    });
    /* 补给来源（U191）：真点下拉 ⇒ 进待应用 ⇒ 改回原值 ⇒ 待应用撤掉。 */
    await step('单位页-补给来源', async()=>{
      if(!u) return;
      const sel = document.getElementById('in_supplied_by_'+u.id);
      if(!sel) throw new Error('找不到补给来源下拉框');
      const key = 'unit_field:'+u.id+':supplied_by';
      const before = sel.value;
      const target = (before==='3') ? '0' : '3';
      sel.value = target;
      sel.dispatchEvent(new Event('change',{bubbles:true}));
      await sleep(400);
      const p = PENDING.find(x=>x.kind==='unit_field' && x.key===key);
      if(!p) throw new Error('改补给来源没进待应用');
      if(String(p.params.value)!==target) throw new Error('待应用里的补给来源不对');
      sel.value = before;
      sel.dispatchEvent(new Event('change',{bubbles:true}));
      await sleep(400);
      if(PENDING.find(x=>x.kind==='unit_field' && x.key===key))
        throw new Error('改回原值后待应用没撤掉');
    });
    await step('总部页-渲染', async()=>{ PAGE='hqs'; show('hqs'); await sleep(1000); });
    await step('总部页-选总部', async()=>{ if(h) pickHq(h.id); await sleep(400); });
    await step('总部页-切标签', async()=>{ pickHqTab('fp'); await sleep(400); });
    await step('总部页-切回标签', async()=>{ pickHqTab('mx'); await sleep(400); });
    await step('总部页-卡车', async()=>{ if(h) hqTrucks(h.id, 4); await sleep(400); });
    /* U193：总部「本回合是否已移动」两态开关（**只在战斗中显示**）。
       真点 ⇒ 进待应用 ⇒ 点回原值 ⇒ 待应用撤掉。 */
    await step('总部页-本回合是否已移动', async()=>{
      if(!h) return;
      const btns = Array.from(document.querySelectorAll('#work .hqcards button.lvlbtn'));
      const movedBtn = btns.find(b=>b.textContent.trim()==='已移动');
      const freeBtn  = btns.find(b=>b.textContent.trim()==='未移动');
      if(!movedBtn && !freeBtn) return;   /* 不在战斗里 ⇒ 这张卡不显示 ⇒ 跳过 */
      if(!movedBtn || !freeBtn) throw new Error('「已移动 / 未移动」两个按钮只找到一个');
      const key = 'hq_field:'+h.id+':moved';
      const hq0 = (VIEW.hqs||[]).find(x=>x.id===h.id);
      const wasMoved = !!(hq0 && hq0.moved===true);
      const target = wasMoved ? freeBtn : movedBtn;
      const back    = wasMoved ? movedBtn : freeBtn;
      target.click(); await sleep(500);
      const p = (PENDING||[]).find(x=>x.kind==='hq_field' && x.key===key);
      if(!p) throw new Error('点「已移动 / 未移动」没进待应用');
      if(p.params.field!=='moved') throw new Error('待应用里的字段不是 moved');
      if(p.params.value!==!wasMoved) throw new Error('待应用里的值不对');
      back.click(); await sleep(500);
      if((PENDING||[]).find(x=>x.kind==='hq_field' && x.key===key))
        throw new Error('点回原值后待应用没撤掉');
    });
    await step('总部页-分支等级', async()=>{ if(h) hqBranchLevel(h.id,'intel',1); await sleep(400); });
    await step('总部页-压制', async()=>{ if(h) hqSuppress(h.id,'intel',1); await sleep(400); });
    await step('总部页-兵库加条目', async()=>{ if(h) openHqPoolModal(h.id); await sleep(400);
                                            closeModal(); await sleep(200); });
    await step('总部页-兵库删条目', async()=>{
      const cur = projectedPool(h); if(cur.length) hqPoolRemove(h.id, cur[0]._o); await sleep(400); });
    await step('卡牌页-渲染', async()=>{ PAGE='cards'; show('cards'); await sleep(1200); });
    /* ⚠️ T5：卡牌状态改成了**按钮**（免费/收费、已用/未用，点一下切状态）——
       这里真点一次：① 按钮文字要跟着状态变 ② 待应用里要出现对应编辑。 */
    await step('卡牌页-状态按钮切换', async()=>{
      const sel = '#work .hcard .acts button[onclick*="cardSetFree"]';
      const btn = document.querySelector(sel);
      if(!btn) throw new Error('卡面上找不到「免费/收费」按钮');
      const before = btn.textContent.trim();
      btn.click(); await sleep(500);
      const after = document.querySelector(sel);
      if(!after) throw new Error('点完按钮后卡面上按钮没了');
      if(after.textContent.trim()===before)
        throw new Error('按钮文字没跟着状态变（仍是 ' + before + '）');
      const pend = (PENDING||[]).filter(p=>p.kind==='card_set' && p.params.field==='is_free');
      if(!pend.length) throw new Error('待应用里没有「免费/收费」的改动');
    });
    await step('卡牌页-持续卡已用按钮', async()=>{
      const btn = document.querySelector('#work .hcard .acts button[onclick*="cardSetUsed"]');
      if(!btn) return;          /* 这个存档的手牌里没有持续卡 ⇒ 跳过（不算失败） */
      btn.click(); await sleep(500);
      const pend = (PENDING||[]).filter(p=>p.kind==='card_set' && p.params.field==='used');
      if(!pend.length) throw new Error('待应用里没有「已使用」的改动');
    });
    await step('卡牌页-换牌', async()=>{
      const c=(VIEW.hand||[])[0]; if(c) openCardPickerModal('hand', c.position); await sleep(500);
      closeModal(); await sleep(200); });
    /* ⚠️ **U187 回归**：空降 / 登陆卡（会召唤单位）**不许直接加到手牌**。
       以前没这一步 ⇒ 核心库那边漏了「单位已被召唤过」的检查也没人发现。
       这里**真看 DOM**：手牌选择器里**不能有**还能点的召唤卡（blocked 的 onclick 是 void 0）。 */
    await step('卡牌页-手牌选择器禁掉空降卡', async()=>{
      const c=(VIEW.hand||[])[0]; if(!c) return;
      openCardPickerModal('hand', c.position); await sleep(700);
      const cells = Array.from(document.querySelectorAll('#spick_grid .pcell'));
      if(!cells.length) throw new Error('手牌选择器里一张卡都没有');
      const clickable = cells.filter(el => /para|naval_assault/.test(el.getAttribute('onclick')||''));
      if(clickable.length) throw new Error(clickable.length + ' 张空降/登陆卡还能点（U187 回归）');
      const greyed = cells.filter(el => /blocked/.test(el.className||''));
      if(!greyed.length) throw new Error('一张卡都没被灰掉（U187 回归）');
      closeModal(); await sleep(200);
    });
    await step('商店页-渲染', async()=>{ PAGE='store'; show('store'); await sleep(1200); });
    await step('商店页-上架新商品', async()=>{ openStoreAddModal(); await sleep(500);
                                              closeModal(); await sleep(200); });
    /* U139：上架一条之后，在表格里改它的价格 ——
       旧写法会发出 `store_set(index=-1)` ⇒ 核心库报错 ⇒ **整批**写不进去。
       这里断言：① 没有负下标的 store_set；② 待上架那条的 entry.price 真的改了。 */
    await step('商店页-上架后调价', async()=>{
      const first = projectedStore()[0];
      if(!first) return;
      storeAddEquip('armor','german');
      await sleep(500);
      const rows = projectedStore();
      const nr = rows[rows.length-1];
      if(!nr || nr.index>=0) return;              /* 没有待上架行 ⇒ 跳过 */
      const el = document.getElementById('st_p_'+nr.e.front+'_'+nr.e.sub+'_'+nr.index);
      if(!el) throw new Error('待上架那行没有价格输入框');
      el.value='23';
      el.dispatchEvent(new Event('input',{bubbles:true}));
      await sleep(500);
      const bad = PENDING.filter(p=>p.kind==='store_set' && p.params && p.params.index<0);
      if(bad.length) throw new Error('发出了负下标的 store_set ⇒ 整批会被拦');
      const adds = PENDING.filter(p=>p.kind==='store_add');
      if(!adds.length) throw new Error('待上架那条不见了');
      const ep = adds[adds.length-1].params.entry;
      if(Number(ep.price)!==23) throw new Error('待上架那条的价格没被改成 23（实际 '+ep.price+'）');
    });
    await step('商店页-下架', async()=>{
      const rows=projectedStore(); const r=rows[0];
      if(r) storeRemove(r.e.front, r.e.sub, r.index); await sleep(400); });
    await step('战区资产页-渲染', async()=>{ PAGE='theater'; show('theater'); await sleep(1000); });
    await step('战区资产页-改次数', async()=>{
      const a=(VIEW.theater_assets||[])[0]; if(!a) return;
      theaterSet(a.asset,'to_use',(a.to_use||0)+1); await sleep(300);
      theaterSet(a.asset,'uses_turn',(a.uses_turn||1)+1); await sleep(300); });
    await step('战区资产页-加一项', async()=>{
      const c=(VIEW.theater_candidates||[])[0]; if(c) openTheaterAddModal(c.asset);
      await sleep(500); closeModal(); await sleep(200); });
    /* ---------- 回合页（两块独立编辑） ----------
       这一页以前**从未在真浏览器里走过** => 这里真点两处：
       ① 总回合上限输入框 —— 改了要进待应用，「实际结算上限」要跟着变，
          **改回原值要能把待应用撤掉**；
       ② 某个目标的期限输入框 —— 同上。 */
    await step('回合页-渲染', async()=>{ PAGE='turns'; show('turns'); await sleep(1000); });
    await step('回合页-改总回合上限', async()=>{
      const t=(VIEW.turns||{});
      if(!t.editable) return;               /* 不在战斗里 => 这一页没内容，跳过 */
      const el=document.getElementById('turns_total');
      if(!el) throw new Error('回合页没有总回合上限输入框');
      const before=String(el.value);
      const next=String(Number(before)+1);
      el.value=next; el.dispatchEvent(new Event('change',{bubbles:true})); await sleep(600);
      const p=(PENDING||[]).find(x=>x.kind==='battle_total_turns');
      if(!p) throw new Error('改总回合上限没进待应用');
      if(Number(p.params.total)!==Number(next)) throw new Error('待应用里的总回合值不对：'+p.params.total);
      const lim=document.getElementById('turns_limit');
      if(!lim) throw new Error('没有「实际结算上限」显示');
      const exp=Number(next)+(t.extra_turns||0);
      if(Number(lim.textContent)!==exp)
        throw new Error('「实际结算上限」没跟着变（'+lim.textContent+' != '+exp+'）');
      el.value=before; el.dispatchEvent(new Event('change',{bubbles:true})); await sleep(600);
      if((PENDING||[]).find(x=>x.kind==='battle_total_turns'))
        throw new Error('改回原值后待应用没撤掉');
    });
    /* ---------- 回合页：「清除恶劣天气」按钮 ---------- */
    await step('回合页-清除恶劣天气按钮', async()=>{
      PAGE='turns'; show('turns'); await sleep(800);
      const btn = document.querySelector('#work button[onclick*="turnsClearWeather"]');
      if(!btn) return;            /* 这个存档没有恶劣天气 ⇒ 跳过（不算失败） */
      if(btn.disabled) throw new Error('有恶劣天气时按钮不该是禁用的');
      const n = () => (PENDING||[]).filter(p=>p.kind==='battle_clear_weather').length;
      const before = n();
      btn.click(); await sleep(600);
      if(n() !== before+1) throw new Error('点「清除恶劣天气」没进待应用');
      const again = document.querySelector('#work button[onclick*="turnsClearWeather"]');
      if(!again) throw new Error('挂起后按钮没了');
      again.click(); await sleep(600);
      if(n() !== before) throw new Error('再点一次没撤掉挂起');
    });
    /* ---------- 回合页：状态列 + 「改回未决」按钮 ---------- */
    await step('回合页-状态列与重置按钮', async()=>{
      PAGE='turns'; show('turns'); await sleep(800);
      const heads = document.querySelectorAll('#work .tbl thead th');
      if(heads.length < 6) throw new Error('回合页表格没有「状态」「操作」两列');
      const btn = document.querySelector('#work .tbl button[onclick*="turnsToggleReset"]');
      if(!btn) return;          /* 这个存档没有可重置的目标 ⇒ 跳过（不算失败） */
      const n = () => (PENDING||[]).filter(p=>p.kind==='battle_objective_reset').length;
      const before = n();
      btn.click(); await sleep(600);
      if(n() !== before+1) throw new Error('点「改回未决」没进待应用');
      const again = document.querySelector('#work .tbl button[onclick*="turnsToggleReset"]');
      if(!again) throw new Error('挂起后按钮没了');
      again.click(); await sleep(600);
      if(n() !== before) throw new Error('再点一次没撤掉挂起');
    });
    await step('回合页-改目标期限', async()=>{
      const t=(VIEW.turns||{});
      if(!t.editable) return;
      const objs=t.objectives||[];
      const o=objs.find(x=>!x.final && x.turns!==null && x.turns!==undefined);
      if(!o) throw new Error('回合页没有可改的目标');
      const el=document.getElementById('turns_obj_'+o.id);
      if(!el) throw new Error('目标 '+o.id+' 没有期限输入框');
      const before=String(el.value);
      const next=String(Number(before)+1);
      el.value=next; el.dispatchEvent(new Event('change',{bubbles:true})); await sleep(600);
      const p=(PENDING||[]).find(x=>x.kind==='battle_objective_turns' && x.key==='turns:obj:'+o.id);
      if(!p) throw new Error('改目标期限没进待应用');
      if(Number(p.params.turns)!==Number(next)) throw new Error('待应用里的期限值不对：'+p.params.turns);
      el.value=before; el.dispatchEvent(new Event('change',{bubbles:true})); await sleep(600);
      if((PENDING||[]).find(x=>x.kind==='battle_objective_turns' && x.key==='turns:obj:'+o.id))
        throw new Error('改回原值后待应用没撤掉');
    });
    await step('战役页-渲染', async()=>{ PAGE='campaign'; show('campaign'); await sleep(1200); });
    /* ⚠️ **U188 回归**：废墟块必须在**路线图下面**（用户 2026-11-25：
       「目前修改废墟功能埋在战役最低下，太难发现了」⇒ 挪到战役第二行）。
       静态断言只比对源码字面量、不验行为（U186 实锤：一条断言把 bug 锁了 46 个 commit）
       ⇒ 这里**真看 DOM 顺序**：废墟块的**上一个兄弟**是路线图块、
       **下一个兄弟**是场景名册块（「可选场景 / 总部」两块已于 2026-12-07 删除）。
       ⚠️ `ruinsBox()` 在**没有废墟时返回空串** ⇒ 存档没废墟就跳过；
          但「有废墟却没渲染出来」是回归 ⇒ 要报错。 */
    await step('战役页-废墟块在路线图下面', async()=>{
      /* 战役明细是**异步**拉的（`loadCampaignDetail()`）⇒ 先等它到位再断言 */
      for(let i=0;i<30 && !CDETAIL;i++) await sleep(200);
      const ruins = (CDETAIL && CDETAIL.ruins) || [];
      const box = document.querySelector('#ruinsbox');
      if(!box){
        if(ruins.length) throw new Error('存档里有 '+ruins.length+' 座废墟，但废墟块没渲染（U188 回归）');
        return;                       /* 这个存档本来就没有废墟 ⇒ 无从验证 */
      }
      const prev = box.previousElementSibling;
      const next = box.nextElementSibling;
      if(!prev || !/路线图|Roadmap/.test(prev.textContent||''))
        throw new Error('废墟块上面不是路线图块（U188 回归）');
      if(!next || !/场景名册|Scenario roster/.test(next.textContent||''))
        throw new Error('废墟块不在场景名册块上面（U188 回归）');
      const r = box.getBoundingClientRect();
      if(r.height<=0) throw new Error('废墟块高度为 0（不可见）');
      const pr = prev.getBoundingClientRect();
      if(pr.top > r.top) throw new Error('废墟块在路线图块上面（U188 回归）');
    });
    await step('回概览', async()=>{ PAGE='overview'; show('overview'); await sleep(900); });
    return log;
  })()
"""


def route_real_click_steps(ws, save_id: str = "") -> list:
    """路线路图：**真鼠标点击**走一遍（返回「步骤 ✓ / ✗ 原因」行）。

    ⚠️ 页面里的 `el.click()` 与直接调 `rgPick()` 都会**绕过 onclick 属性** ⇒
    「onclick 属性写错」只有真鼠标事件能暴露（2026-12-07 实锤：
    `onclick="rgPick(france,s_45_06_france_2)"` 少了引号 ⇒ 节点/页签/清除全点不了，
    而当时的走查全是 JS 直调，一个都没红）。
    """
    out: list = []

    def ok(name):
        out.append("%s ✓" % name)

    def bad(name, why):
        out.append("%s ✗ %s" % (name, why))

    def front():
        cdp_send(ws, "Page.bringToFront")
        time.sleep(0.3)

    def ev(expr, timeout=60):
        front()
        return cdp_eval(ws, expr, timeout=timeout)

    def wait_for(expr, seconds=25):
        t0 = time.time()
        while time.time() - t0 < seconds:
            if ev(expr, timeout=30) is True:
                return True
            time.sleep(0.5)
        return False

    # 存档没开成（后台标签页被节流时开存档那步会超时）⇒ 这里补一次
    if ev("(() => !!(VIEW && VIEW.units))()", timeout=30) is not True:
        if save_id:
            ev("openSave('%s'); 1" % save_id, timeout=120)
        wait_for("(() => !!(VIEW && VIEW.units))()", 60)
    ev('PAGE="campaign"; show("campaign"); 1')
    if not wait_for("(() => !!(RG && RG.fronts "
                    "&& Object.keys(RG.fronts).length))()", 40):
        diag = ev("""(() => ({rg: !!RG,
                              fronts: (RG && RG.fronts)
                                      ? Object.keys(RG.fronts).length : -1,
                              err: (RG && RG.err) || null,
                              loading: !!(RG && RG.loading),
                              view: !!(VIEW && VIEW.units),
                              page: String(PAGE)}))()""")
        out.append("路线路图-真点击 跳过（没有路线图）诊断：%s"
                   % json.dumps(diag, ensure_ascii=False))
        return out

    # 页面被判成隐藏时真鼠标事件会被整条丢弃 ⇒ 先说清楚，别让人去查代码
    _vis = ev("(() => document.visibilityState)()", timeout=30)
    if _vis != "visible":
        bad("路线路图-真点击前置",
            "页面 visibilityState=%r ⇒ 真鼠标事件会被丢弃（先让窗口可见）" % _vis)
        return out

    geo = ev("""
      (() => {
        const gs = Array.from(document.querySelectorAll(".rgsvg g.rgn"));
        if(!gs.length) return null;
        return gs.map(function(el){
          const r = el.getBoundingClientRect();
          return {node: (el.getAttribute("onclick")||""),
                  cx: r.left + r.width/2, cy: r.top + r.height/2,
                  t1: (el.querySelector("text.t1")||{}).textContent || "",
                  tip: (el.querySelector("title")||{}).textContent || "",
                  inView: r.top >= 0 && r.bottom <= window.innerHeight};
        });
      })()
    """)
    if not isinstance(geo, list) or not geo:
        bad("路线路图-取节点坐标", "拿不到节点：%r" % (geo,))
        return out
    ok("路线路图-取节点坐标（%d 个节点）" % len(geo))

    # 显示名：节点标题不能是段 id；边提示不能是会议底层键
    raw_seg = [g["t1"] for g in geo if g["t1"].startswith("s_")]
    if raw_seg:
        bad("路线路图-节点标题是显示名", "还有底层段 id：%r" % raw_seg[:3])
    else:
        ok("路线路图-节点标题是显示名")
    tips = ev("""(() => Array.from(document.querySelectorAll(
                    ".rgsvg path title")).map(function(t){return t.textContent;}))()""")
    if not isinstance(tips, list) or not tips:
        bad("路线路图-边提示是「第 N 次会议」", "拿不到边提示：%r" % (tips,))
    else:
        raw_conf = [t for t in tips if t.startswith("c_")]
        if raw_conf:
            bad("路线路图-边提示是「第 N 次会议」",
                "还有会议底层键：%r" % raw_conf[:3])
        elif not any(("第" in t and "次会议" in t) or "Meeting" in t
                     for t in tips):
            bad("路线路图-边提示是「第 N 次会议」", "提示里没有会议名：%r" % tips[:3])
        else:
            ok("路线路图-边提示是「第 N 次会议」")

    def click_node(idx, name, expect_expr, seconds=25):
        g = ev("""(() => { const gs = Array.from(
                    document.querySelectorAll(".rgsvg g.rgn"));
                  const el = gs[%d]; if(!el) return null;
                  /* 节点可能横向滚出 .rgscroll 框外 ⇒ 真鼠标坐标会落在框外 */
                  el.scrollIntoView({block:"nearest", inline:"center"});
                  const r = el.getBoundingClientRect();
                  return {cx:r.left + r.width/2, cy:r.top + r.height/2,
                          tip:(el.querySelector("title")||{}).textContent||""}; })()"""
               % idx)
        if not isinstance(g, dict) or "cx" not in g:
            bad(name, "节点 %d 不在图上" % idx)
            return False
        front()
        cdp_mouse_click(ws, g["cx"], g["cy"])
        if wait_for(expect_expr, seconds):
            ok(name)
            return True
        bad(name, "真点击后状态没到位：%s（悬停提示 %r）" % (expect_expr, g["tip"]))
        return False

    # 可点 = 有 onclick（**历史节点灰底、无 onclick** ⇒ 点了不该有任何状态变化）
    clickable = [i for i, g in enumerate(geo) if (g.get("node") or "").strip()]
    if not clickable:
        bad("路线路图-真点击终点", "图上没有可点节点（%d 个节点全是历史？）" % len(geo))
        return out
    # 点最后一个可点节点（终点）⇒ 要么路线成形，要么进分叉待定
    last = clickable[-1]
    if not click_node(last, "路线路图-真点击终点",
                      "(() => !!(RG && RG.target "
                      "&& (RG.pending || Object.keys(RG.routes||{}).length)))()"):
        return out

    # 分叉待定 ⇒ 真点击高亮候选前驱
    pend = ev("""(() => (RG && RG.pending)
                   ? (RG.pending.candidates||[]).map(function(c){return String(c.from);})
                   : null)()""")
    if isinstance(pend, list) and pend:
        idx = ev("""(() => { const want = %r;
                     const gs = Array.from(document.querySelectorAll(".rgsvg g.rgn"));
                     for(let i=0;i<gs.length;i++){
                       const oc = gs[i].getAttribute("onclick")||"";
                       if(oc.indexOf(want) >= 0) return i;
                     }
                     return -1; })()""" % pend[0])
        if not isinstance(idx, int) or idx < 0:
            bad("路线路图-真点击分叉候选", "候选 %r 不在图上" % pend[0])
        else:
            click_node(idx, "路线路图-真点击分叉候选",
                       "(() => !!(RG && !RG.pending "
                       "&& Object.keys(RG.routes||{}).length)))()")

    # 登场次数表：每行要有名字
    rows = ev("""(() => Array.from(document.querySelectorAll(
                    ".rgstatbox tbody tr")).map(function(tr){
                      return (tr.children[0]||{}).textContent || ""; }))()""")
    if not isinstance(rows, list) or not rows:
        bad("路线路图-登场次数表有单位名", "没有统计行：%r" % (rows,))
    else:
        noname = [r for r in rows if (not r) or r.startswith("单位 ")]
        if noname:
            bad("路线路图-登场次数表有单位名",
                "还有 %d 行没名字：%r" % (len(noname), noname[:3]))
        else:
            ok("路线路图-登场次数表有单位名（%d 行）" % len(rows))

    # 换终点 ⇒ 路线终点必须换成新的（不能残留旧路线）
    others = [i for i in clickable if i != last]
    if others:
        first = others[0]
        if click_node(first, "路线路图-换终点",
                      "(() => !!(RG && RG.target "
                      "&& (RG.pending || Object.keys(RG.routes||{}).length)))()"):
            end = ev("""(() => { const f = RG.targetFront;
                            const r = (RG.routes||{})[f];
                            if(!r || !r.route) return null;
                            return String(r.route[r.route.length-1]); })()""")
            want = ev("(() => String(RG.target))()")
            if end is not None and want is not None and end != want:
                bad("路线路图-换终点后路线是新终点的",
                    "路线终点 %r ≠ 点选的 %r" % (end, want))
            elif end is None:
                bad("路线路图-换终点后路线是新终点的", "路线没成形（%r）" % (end,))
            else:
                ok("路线路图-换终点后路线是新终点的")

    # 多战线：每条可见战线都要**各自画出一栏图**，并对第二条战线真点一次终点。
    # ⚠️ 2026-12-07：前端早已改成「每条战线一栏并排画」（`rgHTML` 的 `fronts.map`
    #    ⇒ `.rgtree` × N），`.rgtab` 页签与 `RG.front` **都不存在了** ⇒ 原来那步
    #    「真点击战线页签」是**死代码**（`tabs` 恒为 `[]`），多战线存档静默跳过。
    vis = ev("""(() => (typeof rgVisibleFronts === "function")
                   ? rgVisibleFronts() : null)()""")
    trees = ev("""(() => Array.from(document.querySelectorAll(".rgtree"))
                    .map(function(t){ return {
                      title: ((t.querySelector(".rgtitle")||{}).textContent)||"",
                      nodes: t.querySelectorAll(".rgsvg g.rgn").length }; }))()""")
    if not isinstance(vis, list) or not vis:
        bad("路线路图-多战线都画出来了", "拿不到可见战线：%r" % (vis,))
    elif not isinstance(trees, list) or len(trees) != len(vis):
        bad("路线路图-多战线都画出来了",
            "可见战线 %d 条，画出 %d 栏：%r" % (len(vis), len(trees or []), trees))
    elif [x for x in trees if x["nodes"] < 1]:
        bad("路线路图-多战线都画出来了", "有战线一个节点都没画：%r" % (trees,))
    else:
        ok("路线路图-多战线都画出来了（%d 条）" % len(vis))

    if isinstance(vis, list) and len(vis) > 1:
        f2 = vis[1]
        g2 = ev("""(() => { const ts = Array.from(document.querySelectorAll(".rgtree"));
                     if(ts.length < 2) return null;
                     const gs = Array.from(ts[1].querySelectorAll(".rgsvg g.rgn"));
                     for(let i=gs.length-1;i>=0;i--){
                       if((gs[i].getAttribute("onclick")||"").trim()){
                         gs[i].scrollIntoView({block:"nearest", inline:"center"});
                         const r = gs[i].getBoundingClientRect();
                         return {cx:r.left + r.width/2, cy:r.top + r.height/2,
                                 tip:(gs[i].querySelector("title")||{}).textContent||""};
                       }
                     }
                     return {none:true}; })()""")
        if not isinstance(g2, dict):
            bad("路线路图-真点击第二条战线终点", "拿不到第二条战线的节点：%r" % (g2,))
        elif g2.get("none"):
            out.append("路线路图-真点击第二条战线终点 跳过（战线 %s 没有可点节点）" % f2)
        else:
            front()
            cdp_mouse_click(ws, g2["cx"], g2["cy"])
            # 分叉待定 ⇒ 真点候选前驱（候选可能不在这一栏）
            for _ in range(2):
                pend2 = ev("""(() => (RG && RG.pending)
                                ? (RG.pending.candidates||[]).map(function(c){
                                    return String(c.from); }) : null)()""")
                if not (isinstance(pend2, list) and pend2):
                    break
                c2 = ev("""(() => { const want = %r;
                             const gs = Array.from(document.querySelectorAll(".rgsvg g.rgn"));
                             for(let i=0;i<gs.length;i++){
                               if((gs[i].getAttribute("onclick")||"").indexOf(want) >= 0){
                                 gs[i].scrollIntoView({block:"nearest", inline:"center"});
                                 const r = gs[i].getBoundingClientRect();
                                 return {cx:r.left + r.width/2, cy:r.top + r.height/2};
                               }
                             }
                             return null; })()""" % pend2[0])
                if not isinstance(c2, dict):
                    bad("路线路图-真点击第二条战线终点", "候选 %r 不在图上" % pend2[0])
                    break
                front()
                cdp_mouse_click(ws, c2["cx"], c2["cy"])
                time.sleep(1.0)
            if wait_for("(() => !!(RG && (RG.routes||{})[%r]))()" % f2, 20):
                ok("路线路图-真点击第二条战线终点（战线 %s）" % f2)
            else:
                bad("路线路图-真点击第二条战线终点",
                    "点了第二条战线的终点，%r 战线没出路线（悬停提示 %r）"
                    % (f2, g2.get("tip")))

    # 「清除」链接
    clr = ev(r"""(() => { const el = document.querySelector(".rgsel .rgx");
                   if(!el) return null;
                   /* 多战线图更高 ⇒ 这个链接可能在折叠线以下 ⇒ 先滚进视口再取坐标 */
                   el.scrollIntoView({block:"center", inline:"center"});
                   const r = el.getBoundingClientRect();
                   const oc = el.getAttribute("onclick") || "";
                   const m = oc.match(/rgClear\('([^']*)'\)/);
                   return {cx:r.left + r.width/2, cy:r.top + r.height/2,
                           inView: r.top >= 0 && r.bottom <= window.innerHeight,
                           front: m ? m[1] : null}; })()""")
    if isinstance(clr, dict) and "cx" in clr:
        front()
        cdp_mouse_click(ws, clr["cx"], clr["cy"])
        # ⚠️ `rgClear(f)` **只清该战线**：别的战线还有路线时统计会按剩下的路线重算
        #    ⇒ 判据不能写「所有路线都没了」（单战线存档刚好成立，两战线必红）。
        if not clr.get("front"):
            bad("路线路图-真点击「清除」", "清除链接上读不到战线：%r" % (clr,))
            return out
        want = ("(() => { const f = %r; if(!RG) return false;"
                " const rs = RG.routes || {};"
                " if(rs[f]) return false;"
                " return Object.keys(rs).length ? !!RG.stats : !RG.stats; })()"
                % clr["front"])
        if wait_for(want, 15):
            ok("路线路图-真点击「清除」（战线 %s）" % clr["front"])
        else:
            bad("路线路图-真点击「清除」",
                "战线 %s 的路线没清掉（点 (%d,%d) inView=%s）"
                % (clr["front"], clr["cx"], clr["cy"], clr.get("inView")))
    return out


def seed_backup(url, save_id):
    """**造一份备份**（Python 侧，直接调接口）。

    ⚠️ 页面那步只验「能列出、能勾选」—— 造备份放在这里，
    免得页面里出错时**整段走查挂在 timeout 上**（看不出是哪一步）。

    返回造出来的备份条数（0 = 已经有备份了，没动它）。
    """
    import urllib.parse
    base = url.split("?")[0].rsplit("/", 1)[0]
    token = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("t", [""])[0]

    def call(path, payload=None):
        req = urllib.request.Request(
            base + path,
            data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
            headers={"X-Token": token,
                     "Content-Type": "application/json"},
            method="POST" if payload is not None else "GET")
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))

    sid = urllib.parse.unquote(save_id)
    before = (call("/api/backups/preview?save_id=" + save_id).get("backups") or [])
    if before:
        return len(before)
    # 改一个单位的行动力并写回 ⇒ 产生一份备份
    view = call("/api/view/" + save_id)
    units = (view.get("units") or [])
    if not units:
        return 0
    uid = units[0].get("id")
    edits = [{"kind": "unit_field", "params": {"unit_id": uid, "field": "ap", "value": 2}}]
    plan = call("/api/plan", {"save_id": sid, "edits": edits})
    if not plan.get("ok"):
        print("   造备份：plan 失败", plan.get("errors"))
        return 0
    res = call("/api/commit", {"save_id": sid, "edits": edits})
    if not res.get("ok"):
        print("   造备份：commit 失败", res.get("errors"))
        return 0
    after = (call("/api/backups/preview?save_id=" + save_id).get("backups") or [])
    return len(after)


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    url = sys.argv[1]
    port = int(sys.argv[2])
    save_id = sys.argv[3] if len(sys.argv) > 3 else "campaigns%2Fwest.usg"
    #: 第 4 个参数 ``routes`` ⇒ 只跑「真鼠标点击」阶段（调试用，快）
    only_routes = len(sys.argv) > 4 and sys.argv[4] == "routes"

    os.makedirs(PROFILE, exist_ok=True)
    proc = subprocess.Popen([
        EDGE, "--remote-debugging-port=%d" % port,
        "--user-data-dir=%s" % PROFILE,
        "--window-size=1600,1000", "--no-first-run", "--no-default-browser-check",
        url])
    tgt = None
    # ⚠️ Edge 启动时可能同时打开**扩展页**（Tampermonkey 等）⇒
    #    按「第一个 page target」挑会连到扩展页（没有 `openSave`）⇒ 整轮卡住。
    #    ⇒ **优先挑 URL 里带 token 的那个**（token 在 query 里，只有我们的页面有）。
    token = ""
    try:
        from urllib.parse import urlparse, parse_qs
        token = (parse_qs(urlparse(url).query).get("t") or [""])[0]
    except Exception:
        pass
    for _ in range(60):
        time.sleep(1)
        try:
            raw = urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % port, timeout=5).read()
            pages = [t for t in json.loads(raw.decode("utf-8"))
                     if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            mine = [t for t in pages if token and token in (t.get("url") or "")]
            tgt = (mine or pages or [None])[0]
            if tgt:
                break
        except Exception:
            continue
    if not tgt:
        print("!! 拿不到调试目标（Edge 没起来？）")
        proc.terminate()
        return 1
    ws = websocket.create_connection(tgt["webSocketDebuggerUrl"], timeout=30,
                                     max_size=20 * 1024 * 1024)
    cdp_eval(ws, "1")
    cdp_send(ws, "Runtime.enable")
    cdp_send(ws, "Log.enable")
    # ⚠️ 窗口被遮住/最小化时页面是 `visibilityState=hidden`，这时
    #    `Input.dispatchMouseEvent` 的事件**整条被丢弃**（事件到不了文档，
    #    捕获监听器一条都收不到）⇒ 「真点击」阶段会**假红**
    #    （2026-12-07 实测：只有一行 `visibilityState=hidden` 之差）。
    #    焦点仿真只改可见性/焦点，**不影响 onclick 属性解析** ⇒ 真 bug 照样暴露。
    cdp_call(ws, "Emulation.setFocusEmulationEnabled", {"enabled": True},
             timeout=30)
    for _ in range(40):
        info = cdp_eval(ws, "(() => ({has: typeof openSave}))()")
        if isinstance(info, dict) and info.get("has") == "function":
            break
        time.sleep(0.5)

    # ⚠️ **全新 profile 首次启动时 Edge 会另开首启标签页** ⇒ 修改器页面退到后台
    #    ⇒ 后台标签页的定时器被节流（1s 一次；隐藏 5 分钟后 1 分钟一次）
    #    ⇒ 走查里几十个 sleep 全被拉长，整段超 600s 上限（实测两次超时）。
    #    ⇒ 开存档前 + 走查前各把页面提到前台一次。
    cdp_send(ws, "Page.bringToFront")

    cdp_eval(ws, """
      (async () => {
        const sleep = ms => new Promise(r=>setTimeout(r,ms));
        openSave('%s');
        for(let i=0;i<80;i++){ await sleep(250); if(VIEW && VIEW.units) break; }
        for(let i=0;i<80;i++){ await sleep(250); if(window.CATALOG) break; }
        return true;
      })()
    """ % save_id)

    # 先造一份备份（页面那步要验「能列出、能勾选」⇒ 必须先有备份）
    try:
        n = seed_backup(url, save_id)
        print("   （巡检前造备份：%d 份）" % n)
    except Exception as exc:
        print("   造备份失败（不致命，继续走查）：", exc)

    # ⚠️ **走查脚本比单步评测慢得多**（几十步 × 每步 sleep + 重渲染）
    # ⇒ 120s 的默认上限不够，整段会**一步结果都拿不到**（只回一个 timeout）。
    click_fail = 0
    if not only_routes:
        cdp_send(ws, "Page.bringToFront")
        log = cdp_eval(ws, WALK, timeout=600)
        print("=== 走查步骤 ===")
        if isinstance(log, dict):
            print("  脚本整体失败：", json.dumps(log, ensure_ascii=False)[:400])
        for line in (log or []):
            print("  ", line)

    # ---- 路线路图：真鼠标点击（JS 直调绕不过 onclick 属性写错）----
    print("\n=== 路线路图 · 真鼠标点击 ===")
    for line in route_real_click_steps(ws, save_id):
        print("  ", line)
        if "✗" in line:
            click_fail += 1
    if click_fail:
        print("  真点击阶段失败 %d 步" % click_fail)

    time.sleep(1)
    print("\n=== 控制台异常 / 报错 ===")
    seen = set()
    n = 0
    for ev in EVENTS:
        m = ev.get("method")
        if m == "Runtime.exceptionThrown":
            d = ev["params"]["exceptionDetails"]
            txt = d.get("exception", {}).get("description") or d.get("text")
            key = (txt, d.get("url"), d.get("lineNumber"))
            if key in seen:
                continue
            seen.add(key)
            n += 1
            print("  [%d] %s" % (n, (txt or "")[:300]))
            print("      %s:%s" % ((d.get("url") or "").split("/")[-1], d.get("lineNumber")))
        elif m == "Log.entryAdded":
            e = ev["params"]["entry"]
            if e.get("level") == "error":
                key = (e.get("text"), e.get("url"))
                if key in seen:
                    continue
                seen.add(key)
                n += 1
                print("  [%d] %s  (%s)" % (n, e.get("text", "")[:250],
                                           (e.get("url") or "").split("/")[-1]))
        elif m == "Runtime.consoleAPICalled":
            p = ev["params"]
            if p.get("type") in ("error", "assert"):
                txt = " ".join(str(a.get("value", a.get("description", "")))
                               for a in p.get("args", []))
                if (txt,) in seen:
                    continue
                seen.add((txt,))
                n += 1
                print("  [%d] console.%s: %s" % (n, p.get("type"), txt[:250]))
    print("\n共 %d 条异常" % n)

    ws.close()
    proc.terminate()
    return 0 if (n == 0 and click_fail == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
