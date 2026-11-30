# -*- coding: utf-8 -*-
"""自动生成 Steam 创意工坊要用的**预览图**与**封面**（真界面截图，不摆拍）。

```bat
python tools\\steam_shots.py            # 截图 + 生成封面
python tools\\steam_shots.py --dry      # 只看要拍哪些，不动手
```

**为什么要有这个脚本**

Steam 创意工坊的预览图要跟版本走；每次更新都手截一遍既慢又容易忘。
⇒ 把「开隔离服务 → 拉真界面 → 按页截图 → 拼封面」固化成一条命令。

**安全性**

* 全程**隔离**：存档用**副本**、appdata 与 profile 都落在 `.scratch/`；
  **不碰玩家存档**（`%LOCALAPPDATA%\\.uoc2\\save`）。
* 需要**系统 Python**（随包 python 没有 pip、装不了 websocket-client）。

**产物**

```
steam/art/previews/01-overview.png … 07-campaign.png   ← 1920×1080 真界面
steam/art/cover.png                                    ← 拼出来的封面
```
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRATCH = REPO / ".scratch" / "steam_shots"
HOME = SCRATCH / "home"
APPDATA = SCRATCH / "appdata" / ".uoc2"
PROFILE = SCRATCH / "profile"
OUT_PREVIEWS = REPO / "steam" / "art" / "previews"
OUT_COVER = REPO / "steam" / "art" / "cover.png"

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9411

#: (文件名, 页面 key, 页面中文名)
PAGES = [
    ("01-overview", "overview", "概览"),
    ("02-units", "units", "单位"),
    ("03-hqs", "hqs", "总部"),
    ("04-cards", "cards", "卡牌"),
    ("05-store", "store", "商店"),
    ("06-theater", "theater", "战区资产"),
    ("07-campaign", "campaign", "战役"),
]

W, H = 1920, 1080

#: 封面文案（改版时只改这里）
COVER_TITLE = "统一指挥 2 存档修改器"
COVER_SUB = "直接改存档：单位 · 总部 · 卡牌 · 商店 · 战区资产"
COVER_FOOT = "Unity of Command II ｜ Windows ｜ 解压即用，不联网"


def log(m: str) -> None:
    print(m, flush=True)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------- CDP 小工具
class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0

    def send(self, method, params=None):
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method,
                                 "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("%s: %s" % (method, msg["error"]))
                return msg.get("result", {})

    def eval(self, expr, timeout=60):
        r = self.send("Runtime.evaluate",
                      {"expression": expr, "awaitPromise": True,
                       "returnByValue": True})
        res = r.get("result", {})
        if res.get("subtype") == "error" or r.get("exceptionDetails"):
            raise RuntimeError("JS 报错: %s" % r.get("exceptionDetails"))
        return res.get("value")


def connect_debugger(port, timeout=60):
    import websocket
    tgt = None
    for _ in range(timeout):
        time.sleep(1)
        try:
            raw = urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % port, timeout=5).read()
            for t in json.loads(raw.decode("utf-8")):
                if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                    tgt = t
                    break
            if tgt:
                break
        except Exception:
            continue
    if not tgt:
        raise RuntimeError("拿不到调试目标（Edge 没起来？）")
    ws = websocket.create_connection(tgt["webSocketDebuggerUrl"], timeout=60,
                                     max_size=64 * 1024 * 1024)
    return CDP(ws)


# ---------------------------------------------------------------- 主流程
def run(dry: bool = False, cover_only: bool = False) -> int:
    log("=" * 66)
    log("Steam 预览图 / 封面生成")
    log("=" * 66)
    log("隔离 appdata : %s" % APPDATA)
    log("隔离 profile : %s" % PROFILE)
    log("输出         : %s" % OUT_PREVIEWS)
    for name, page, cn in PAGES:
        log("  · %-14s %s" % (name, cn))
    if dry:
        log("[-- ] dry run：不做任何写入")
        return 0

    # 1) 隔离环境 + 存档副本
    saves_dir = APPDATA / "save" / "campaigns"
    saves_dir.mkdir(parents=True, exist_ok=True)
    (HOME / "data" / "cache").mkdir(parents=True, exist_ok=True)
    (HOME / "bak").mkdir(parents=True, exist_ok=True)
    real = Path(os.environ["LOCALAPPDATA"]) / ".uoc2" / "save" / "campaigns"
    copies = sorted(real.glob("*.usg"))
    if not copies:
        log("[NG ] 找不到玩家存档（%s）" % real)
        return 1
    src = copies[0]
    dst = saves_dir / src.name
    shutil.copy2(src, dst)
    save_id = "campaigns%2F" + src.name
    log("存档副本     : %s（原件不动）" % dst.name)

    # 2) 起隔离服务
    env = dict(os.environ)
    env["UOC2_APPDATA"] = str(APPDATA)
    env["UOC2_MODIFIER_HOME"] = str(HOME)
    env["UOC2_BAK_DIR"] = str(HOME / "bak")
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(
        [str(REPO / "python" / "python.exe"), "-u", "-m",
         "save_modifier_web.server", "--serve", "--no-window", "--no-browser"],
        cwd=str(REPO), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace")
    url = None
    t0 = time.time()
    while time.time() - t0 < 60:
        line = proc.stdout.readline()
        if not line:
            break
        if "http://" in line:
            url = line[line.index("http://"):].strip()
            break
    if not url:
        log("[NG ] 服务没起来")
        proc.kill()
        return 1
    log("服务         : %s" % url)

    edge_proc = None
    try:
        # 3) 起 Edge（headless：截图不需要窗口，但**扩展不装** ⇒ 快）
        port = free_port()
        edge_proc = subprocess.Popen(
            [EDGE, "--remote-debugging-port=%d" % port,
             "--user-data-dir=%s" % PROFILE,
             "--window-size=%d,%d" % (W, H),
             "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--disable-component-update",
             "--disk-cache-size=16", "--headless=new",
             "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = connect_debugger(port)
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Emulation.setDeviceMetricsOverride",
                 {"width": W, "height": H, "deviceScaleFactor": 1,
                  "mobile": False})

        OUT_PREVIEWS.mkdir(parents=True, exist_ok=True)
        shot_ok = 0
        pages = [] if cover_only else PAGES
        for name, page, cn in pages:
            target = "%s&open=%s&page=%s" % (url, save_id, page)
            cdp.send("Page.navigate", {"url": target})
            # 等这一页真的画出来（work 容器有内容且不是占位）
            ok = False
            for _ in range(40):
                time.sleep(0.5)
                try:
                    v = cdp.eval(
                        "(()=>{const w=document.getElementById('work');"
                        "return !!w && w.innerHTML.length>300 "
                        "&& !/正在加载游戏目录/.test(w.innerText||'');})()")
                except Exception:
                    v = False
                if v:
                    ok = True
                    break
            if not ok:
                log("  [NG ] %s 没渲染出来" % cn)
                continue
            time.sleep(1.5)          # 等贴图 / 字体 / 动画落定
            data = cdp.send("Page.captureScreenshot",
                            {"format": "png", "captureBeyondViewport": False})
            import base64
            raw = base64.b64decode(data["data"])
            p = OUT_PREVIEWS / ("%s.png" % name)
            p.write_bytes(raw)
            log("  [OK ] %-14s %s（%.0f KB）" % (cn, p.name, len(raw) / 1024))
            shot_ok += 1

        if shot_ok == 0 and not cover_only:
            log("[NG ] 一张都没拍到")
            return 1

        # 4) 封面（用第一张界面图 + 文字）
        cover = make_cover(OUT_PREVIEWS / "01-overview.png")
        if cover:
            log("  [OK ] 封面 %s（%.0f KB）" % (OUT_COVER.name,
                                          OUT_COVER.stat().st_size / 1024))
        log("")
        log("完成：预览图 %d 张 + 封面 1 张" % shot_ok)
        log("⚠️ Steam 的主预览图有**尺寸/比例要求**（以 Steamworks 后台的报错为准）——")
        log("   若被拒，在这里调 W/H 后重跑。")
        return 0
    finally:
        try:
            if edge_proc:
                edge_proc.kill()
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass


def _fit(draw, text, path, max_w, start, floor=40):
    """把 text 缩到能塞进 max_w 的最大字号（中文按字号≈字宽估算，再用 textbbox 校正）。"""
    from PIL import ImageFont
    size = start
    while size > floor:
        f = ImageFont.truetype(path, size)
        w = draw.textbbox((0, 0), text, font=f)[2]
        if w <= max_w:
            return f
        size -= 2
    return ImageFont.truetype(path, floor)


def make_cover(shot: Path):
    """用界面截图拼一张封面（左标题栏 + 右界面图，裁切填充）。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        log("  [-- ] 没装 Pillow ⇒ 跳过封面（pip install pillow）")
        return False
    if not shot.is_file():
        return False

    font_path = None
    for cand in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc",
                 r"C:\Windows\Fonts\simhei.ttf"):
        if Path(cand).is_file():
            font_path = cand
            break
    if font_path is None:
        log("  [-- ] 找不到中文字体 ⇒ 跳过封面")
        return False

    base = Image.new("RGB", (W, H), (17, 20, 26))
    draw = ImageDraw.Draw(base)

    # ---- 左栏 ----
    LEFT = 1000
    draw.rectangle([0, 0, LEFT, H], fill=(24, 28, 36))
    pad = 80
    inner = LEFT - pad * 2
    f_title = _fit(draw, COVER_TITLE, font_path, inner, 96, floor=48)
    f_sub = _fit(draw, COVER_SUB, font_path, inner, 42, floor=26)
    f_foot = _fit(draw, COVER_FOOT, font_path, inner, 30, floor=20)

    y = 300
    draw.text((pad, y), COVER_TITLE, font=f_title, fill=(236, 240, 246))
    y += f_title.size + 28
    draw.text((pad, y), COVER_SUB, font=f_sub, fill=(150, 200, 255))
    draw.text((pad, H - 120), COVER_FOOT, font=f_foot, fill=(140, 146, 158))

    # ---- 右侧：整张界面图作为"贴片"（按宽度铺满，卡片紧贴图，不裁画面）----
    im = Image.open(shot).convert("RGB")
    avail_w = W - 60 - (LEFT + 50)
    scale = avail_w / im.width
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    pad = 18
    cx = LEFT + 50
    cy = (H - im.height) // 2
    draw.rounded_rectangle(
        [cx - pad, cy - pad, cx + im.width + pad, cy + im.height + pad],
        radius=10, fill=(31, 36, 46), outline=(58, 66, 80), width=2)
    draw.rectangle([cx - pad, cy - pad, cx - pad + 6, cy + im.height + pad],
                   fill=(86, 150, 230))
    base.paste(im, (cx, cy))

    OUT_COVER.parent.mkdir(parents=True, exist_ok=True)
    base.save(OUT_COVER, "PNG")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--cover-only", action="store_true",
                    help="只重拼封面（不重拍预览图）")
    args = ap.parse_args()
    return run(args.dry, args.cover_only)


if __name__ == "__main__":
    sys.exit(main())
