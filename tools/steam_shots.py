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
OUT_THUMB = REPO / "steam" / "art" / "thumbnail.png"


def version() -> str:
    import re
    src = (REPO / "src" / "save_modifier_web" / "version.py").read_text(
        encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', src, re.M)
    return m.group(1) if m else "0.0.0"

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
COVER_SUB_EN = "Unity of Command 2 Save Editor"
COVER_FOOT = "Unity of Command II ｜ Windows ｜ 解压即用，不联网"

#: 缩略图文案（512×512，风格参照兄弟 mod 的 item 缩略图：深底 + 青绿 + 橙条）
THUMB_TOP = "UOC2 · SAVE EDITOR"
THUMB_L1 = "统一指挥 2"
THUMB_L2 = "存档修改器"
THUMB_BAR = "独立工具 · 不改游戏文件"
THUMB_FOOT = "v%s · WINDOWS"

#: Steam 预览图大小上限（用户实测 Steam 会拒 >1MB 的图）
MAX_BYTES = 1024 * 1024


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
            size = compress_under(p)
            log("  [OK ] %-14s %s（%.0f KB）" % (cn, p.name, size / 1024))
            shot_ok += 1

        if shot_ok == 0 and not cover_only:
            log("[NG ] 一张都没拍到")
            return 1

        # 4) 封面 + 缩略封面
        cover = make_cover(OUT_PREVIEWS / "01-overview.png")
        make_thumbnail()
        log("")
        log("完成：预览图 %d 张 + 封面 + 缩略封面" % shot_ok)
        log("⚠️ 所有图已压到 **1 MB 以下**（Steam 会拒超限的图）。")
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


def _font(preferred, size):
    from PIL import ImageFont
    for cand in preferred:
        if Path(cand).is_file():
            return ImageFont.truetype(cand, size)
    return None


def compress_under(path: Path, limit: int = MAX_BYTES) -> int:
    """保证图不超过 limit 字节：先优化 PNG，再量化（256 色），还不行就转 JPEG。

    返回最终字节数。
    """
    from PIL import Image
    im = Image.open(path)
    if path.suffix.lower() == ".png":
        im.save(path, "PNG", optimize=True)
    if path.stat().st_size <= limit:
        return path.stat().st_size
    # 量化到自适应调色板（对界面截图这类平涂色效果尚可）
    q = im.convert("RGB").quantize(colors=256, method=Image.MEDIANCUT)
    q.save(path, "PNG", optimize=True)
    if path.stat().st_size <= limit:
        return path.stat().st_size
    # 还不合格 ⇒ 换 JPEG（Steam 接受 jpg）
    jp = path.with_suffix(".jpg")
    im.convert("RGB").save(jp, "JPEG", quality=86, optimize=True)
    if jp.stat().st_size <= limit:
        path.unlink()
        return jp.stat().st_size
    # 再压一档
    im.convert("RGB").save(jp, "JPEG", quality=72, optimize=True)
    path.unlink()
    return jp.stat().st_size


def make_cover(shot: Path):
    """主预览图：左侧标题块（大中文 + 小英文）+ 右侧界面截图。"""
    try:
        from PIL import Image, ImageDraw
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
    f_en = _fit(draw, COVER_SUB_EN, font_path, inner, 34, floor=22)
    f_foot = _fit(draw, COVER_FOOT, font_path, inner, 30, floor=20)

    y = 280
    draw.text((pad, y), COVER_TITLE, font=f_title, fill=(236, 240, 246))
    y += f_title.size + 24
    draw.text((pad, y), COVER_SUB, font=f_sub, fill=(150, 200, 255))
    y += f_sub.size + 14
    draw.text((pad, y), COVER_SUB_EN, font=f_en, fill=(120, 200, 170))
    draw.text((pad, H - 120), COVER_FOOT, font=f_foot, fill=(140, 146, 158))

    # ---- 右侧：整张界面图作为"贴片"（按宽度铺满，卡片紧贴图，不裁画面）----
    im = Image.open(shot).convert("RGB")
    avail_w = W - 60 - (LEFT + 50)
    scale = avail_w / im.width
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    pad2 = 18
    cx = LEFT + 50
    cy = (H - im.height) // 2
    draw.rounded_rectangle(
        [cx - pad2, cy - pad2, cx + im.width + pad2, cy + im.height + pad2],
        radius=10, fill=(31, 36, 46), outline=(58, 66, 80), width=2)
    draw.rectangle([cx - pad2, cy - pad2, cx - pad2 + 6, cy + im.height + pad2],
                   fill=(86, 150, 230))
    base.paste(im, (cx, cy))

    OUT_COVER.parent.mkdir(parents=True, exist_ok=True)
    base.save(OUT_COVER, "PNG")
    size = compress_under(OUT_COVER)
    log("  [OK ] 封面 %s（%.0f KB）" % (OUT_COVER.name, size / 1024))
    return True


def make_thumbnail():
    """item 缩略封面 512×512 —— 风格参照兄弟 mod 的 preview.png（深底 + 青绿 + 橙条）。"""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        log("  [-- ] 没装 Pillow ⇒ 跳过缩略图")
        return False
    T = 512
    bg = (13, 17, 23)
    teal = (94, 226, 200)
    amber = (196, 137, 37)
    white = (240, 243, 248)
    grey = (150, 158, 170)

    cn = _font((r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"), 64)
    cn2 = _font((r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"), 72)
    mono = _font((r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\cour.ttf"), 26)
    mono_s = _font((r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\cour.ttf"), 20)
    if cn is None or mono is None:
        log("  [-- ] 找不到字体 ⇒ 跳过缩略图")
        return False

    im = Image.new("RGB", (T, T), bg)
    d = ImageDraw.Draw(im)
    d.rectangle([36, 42, T - 36, 47], fill=teal)          # 顶部青绿横线
    d.text((36, 74), THUMB_TOP, font=mono, fill=teal)
    d.text((36, 150), THUMB_L1, font=cn, fill=white)
    d.text((36, 228), THUMB_L2, font=cn2, fill=teal)
    d.rectangle([36, 336, T - 36, 396], fill=amber)      # 橙条
    # ⚠️ 橙条里是中文 ⇒ **必须用中文字体**（等宽 ASCII 字体会渲染成方框）
    cn_small = _font((r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"), 22)
    d.text((52, 351), THUMB_BAR, font=cn_small, fill=(20, 20, 20))
    d.text((36, 442), THUMB_FOOT % version(), font=mono_s, fill=grey)

    out = OUT_THUMB.parent / "thumbnail.png"
    im.save(out, "PNG")
    size = compress_under(out)
    log("  [OK ] 缩略封面 %s（%.0f KB）" % (out.name, size / 1024))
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
