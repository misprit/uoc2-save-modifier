# -*- coding: utf-8 -*-
"""生成 Steam 创意工坊的**提交内容树**（从 dist 的成品 zip 解出来），并自检。

```bat
python tools\\steam_build.py            # 生成 + 自检
python tools\\steam_build.py --dry      # 只看要做什么
```

**为什么不在 `dist/` 里手工放 Steam 那套东西**

* `dist/` = **构建产物目录**（在 .gitignore 里；规矩是「只保留当前版本那一份 zip」）；
* Steam 的**素材与文案**（标题 / 描述 / 封面 / 预览图）是**源资产** ——
  要版本管理、要评审、要能回滚 ⇒ 必须进 git（`steam/item/`、`steam/art/`）；
* Steam 的**提交文件**（要上传给 Steam 的那棵内容树）是**可再生的构建产物** ——
  由 `dist/` 里那一份成品 zip 解出来就行 ⇒ 放 `steam/build/`（gitignore），
  **不必在 dist 里再存一份**（同一份内容两个地方 = 迟早不一致）。

**产物布局**

```
steam/build/v1.5.1/          ← 上传给 Steam 的内容树（= 包解压后的内容，不含顶层目录名）
├─ 统一指挥2存档修改器.exe   ← 玩家唯一要点的东西
├─ run.bat / run_web.bat
├─ python/ src/ docs/ tests/
└─ steam-manifest.json       ← 本脚本生成的清单（文件数 / 总字节 / sha256）
```

⚠️ **上传前必须自己确认的两件事**（本脚本管不了）：
① Steamworks 侧能不能给这个游戏发「工具类」item（见 `steam/README.md` 的前置条件）；
② 这个 item 的**分类 / 标签**选哪个。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DIST = REPO / "dist"
OUT_ROOT = REPO / "steam" / "build"

#: 包根目录名（build_dist.py 打的顶层目录）
PKG_PREFIX = "uoc2-save-modifier"

#: 内容树里**必须**有的东西（少一个就是在发坏包）
REQUIRED = (
    "统一指挥2存档修改器.exe",   # 玩家唯一要点的入口
    "run.bat",
    "run_web.bat",
    "python/python.exe",
    "src/save_modifier_web/server.py",
    "src/save_modifier_web/web/index.html",
    "src/save_modifier_web/web/i18n.json",
    "src/save_modifier_web/version.py",
    "src/save_modifier_core/__init__.py",
    "src/save_modifier_core/data/campaign_index.json",
)


def version() -> str:
    src = (REPO / "src" / "save_modifier_web" / "version.py").read_text(
        encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', src, re.M)
    return m.group(1) if m else "0.0.0"


def log(msg: str) -> None:
    print(msg, flush=True)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _vdf_escape(s: str) -> str:
    """VDF（KeyValues）字符串转义：反斜杠与引号。

    ⚠️ **换行保持字面**（兄弟 mod 已验证的写法：`workshop_item.vdf` 里
    description 就是跨行的字面换行，Steam 能正常读）。
    """
    return s.replace("\\", "\\\\").replace('"', '\\"')


def write_vdf(tag: str, ver: str, content_dir: Path, preview: Path,
              title: str, description: str, changenote: str,
              publishedfileid: str = "") -> Path:
    """生成 Steamworks 的 item 提交文件 `workshop_item.vdf`。

    ⚠️ 格式**照兄弟 mod 已验证的那份**（同一个游戏、同一个创意工坊）：
    `appid / publishedfileid / contentfolder / previewfile / visibility /
    title / description / changenote`。
    """
    out = OUT_ROOT / ("workshop_item_%s.vdf" % tag)
    body = [
        '"workshopitem"',
        "{",
        '    "appid" "809230"',
        '    "publishedfileid" "%s"' % publishedfileid,
        '    "contentfolder" "%s"' % _vdf_escape(str(content_dir)),
        '    "previewfile" "%s"' % _vdf_escape(str(preview)),
        '    "visibility" "0"',
        '    "title" "%s"' % _vdf_escape(title),
        '    "description" "%s"' % _vdf_escape(description),
        '    "changenote" "%s"' % _vdf_escape(changenote),
        "}",
        "",
    ]
    with io.open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(body))
    return out


def build(dry: bool = False) -> int:
    ver = version()
    tag = "v" + ver
    zpath = DIST / ("uoc2-save-modifier-%s.zip" % tag)
    out = OUT_ROOT / tag

    log("=" * 66)
    log("Steam 提交内容树生成（%s）" % tag)
    log("=" * 66)
    log("版本号   : %s（来源 src/save_modifier_web/version.py）" % ver)
    log("成品 zip : %s" % zpath)
    log("输出目录 : %s" % out)

    if not zpath.is_file():
        log("[NG ] 成品 zip 不存在 —— 先跑 tools\\build_dist.py")
        return 1

    if dry:
        log("[-- ] dry run：不做任何写入")
        return 0

    # ---- 1. 解到临时目录（先解后搬，别半途失败留下半个内容树）----
    tmp = OUT_ROOT / (tag + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(str(tmp))
    src_root = tmp / PKG_PREFIX
    if not src_root.is_dir():
        # 包根目录名变了 —— 不猜，直接报出来让人改脚本
        log("[NG ] 包内没找到顶层目录 %s/；实际顶层是：%s"
            % (PKG_PREFIX, [p.name for p in tmp.iterdir()][:5]))
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    # ---- 2. 必需文件自检（**在搬之前** ⇒ 坏包不会进 build/）----
    missing = [r for r in REQUIRED if not (src_root / r).is_file()]
    if missing:
        log("[NG ] 内容树缺 %d 个必需文件：" % len(missing))
        for r in missing:
            log("        - %s" % r)
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    # ---- 3. 版本号自检：包里的 version.py 必须是同一个版本 ----
    vpy = (src_root / "src/save_modifier_web/version.py").read_text(
        encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', vpy, re.M)
    pkg_ver = m.group(1) if m else "?"
    if pkg_ver != ver:
        log("[NG ] 包里的版本号（%s）与仓库（%s）不一致 —— 别发" % (pkg_ver, ver))
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    # ---- 4. 落位 ----
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_root), str(out))
    shutil.rmtree(tmp, ignore_errors=True)

    # ---- 5. 清单 ----
    files = []
    total = 0
    for p in sorted(out.rglob("*")):
        if p.is_file():
            data = p.read_bytes()
            total += len(data)
            files.append({
                "path": p.relative_to(out).as_posix(),
                "size": len(data),
                "sha256": _sha256(data),
            })
    manifest = {
        "tool": "统一指挥 2 存档修改器",
        "version": ver,
        "tag": tag,
        "source_zip": zpath.name,
        "source_zip_sha256": _sha256(zpath.read_bytes()),
        "file_count": len(files),
        "total_bytes": total,
        "files": files,
    }
    mpath = out / "steam-manifest.json"
    with io.open(mpath, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(manifest, ensure_ascii=False, indent=1))

    log("")
    log("[OK ] 内容树就绪：%s" % out)
    log("       文件数 %d ｜ 总大小 %.1f MB" % (len(files), total / 1048576.0))
    log("       清单：steam-manifest.json")

    # ---- 6. 生成 Steam 提交文件（workshop_item.vdf）----
    item_dir = REPO / "steam" / "item"
    title = (item_dir / "title.txt").read_text(encoding="utf-8").strip().splitlines()[0]
    description = (item_dir / "description.md").read_text(encoding="utf-8").strip()
    # changenote = changelog.md 里最新的一段（第一个 "## " 标题到下一个 "## "）
    cl = (item_dir / "changelog.md").read_text(encoding="utf-8")
    parts = cl.split("\n## ")
    changenote = ""
    if len(parts) >= 2:
        sec = parts[1].strip()
        lines = sec.splitlines()
        head = lines[0].strip()
        rest = "\n".join(lines[1:]).strip()
        changenote = ("%s\n%s" % (head, rest)).strip()
    preview = REPO / "steam" / "art" / "cover.png"
    if not preview.is_file():
        preview = REPO / "steam" / "art" / "thumbnail.png"
    # publishedfileid：首次上传后回填到 item_id.txt（没有就留空）
    idfile = item_dir / "item_id.txt"
    pfid = ""
    if idfile.is_file():
        for line in idfile.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pfid = line
                break
    vdf = write_vdf(tag, ver, out, preview, title, description, changenote, pfid)
    log("[OK ] Steam 提交文件：%s" % vdf.name)
    log("       previewfile = %s" % preview.name)
    log("       ⚠️ 首次上传后把 item 的 publishedfileid 回填到 steam/item/item_id.txt")

    log("")
    log("下一步（在 Steamworks 后台，见 steam/README.md）：")
    log("  1) 把 %s 里的**全部内容**作为该 item 的上传目录" % out)
    log("  2) 标题/描述/更新说明已在 %s 里生成好，直接复制" % vdf.name)
    log("  3) 封面 %s，缩略封面 steam/art/thumbnail.png，预览图 steam/art/previews/" % preview.name)
    log("  4) 上传后回填 steam/item/item_id.txt 与 docs/发布清单.md")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只看要做什么，不动手")
    args = ap.parse_args()
    return build(args.dry)


if __name__ == "__main__":
    sys.exit(main())
