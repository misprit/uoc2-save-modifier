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
ITEM_DIR = REPO / "steam" / "item"

#: 包根目录名（build_dist.py 打的顶层目录）
PKG_PREFIX = "uoc2-save-modifier"

#: **上传内容 = 那一个修改器压缩包**（作者 2026-11-30 拍板：
#: 「我们只在创意工坊发布修改器压缩包」⇒ 与 GitHub 分发的是**同一份** zip）。
#:
#: ⚠️ 因此**不要**在 Steam 上另做一套"精简内容" —— 那会让两个渠道发的东西不一致，
#: 玩家下载到的 zip 与 GitHub 那边对不上号。
#: ⇒ contentfolder 里**只有那一个 zip**；清单（manifest）写在 contentfolder **外面**，
#: 否则它也会被上传给玩家。
CONTENT_ZIP_NAME = "统一指挥2存档修改器-v%s.zip"

#: 压缩包里**必须**有的东西（少一个就是在发坏包）
REQUIRED = (
    "uoc2-save-modifier/统一指挥2存档修改器.exe",   # 玩家唯一要点的入口
    "uoc2-save-modifier/run.bat",
    "uoc2-save-modifier/run_web.bat",
    "uoc2-save-modifier/python/python.exe",
    "uoc2-save-modifier/src/save_modifier_web/server.py",
    "uoc2-save-modifier/src/save_modifier_web/web/index.html",
    "uoc2-save-modifier/src/save_modifier_web/web/i18n.json",
    "uoc2-save-modifier/src/save_modifier_web/version.py",
    "uoc2-save-modifier/src/save_modifier_core/__init__.py",
    "uoc2-save-modifier/src/save_modifier_core/data/campaign_index.json",
)

#: **分语言的源文案**（Steam 创意工坊的标题/描述**按语言分槽存放**）。
#:
#: ⚠️ **SteamCMD 只能写默认槽（english）** —— VDF 里没有语言字段
#: （官方文档的键只有 appid/publishedfileid/contentfolder/previewfile/
#: visibility/title/description/changenote）⇒ 别的语言只能在
#: **Steam 客户端 / 社区网页的编辑窗口**里逐语言填。
#:
#: 语言码用 Steam 的 **API 语言码**（schinese / tchinese / english …）。
LANG_FILES = {
    "en": ("title.en.txt", "description.en.md"),
    "zh-CN": ("title.zh-CN.txt", "description.zh-CN.md"),
}

#: SteamCMD 上传默认写 english 槽 ⇒ VDF 默认取英文那份。
DEFAULT_LANG = "en"

#: 源文案里的版本占位符（由本脚本替换成真实版本号 ⇒ 不会写死成旧版本）。
VERSION_PLACEHOLDER = "{version}"

#: SteamCMD 的 visibility 枚举（**与游戏内那套不是一回事** —— 实测，勿混用）：
#: `0` = 公开列出，`2` = 私有，`3` = 未列出。
VISIBILITY = {"public": "0", "private": "2", "unlisted": "3"}


def read_texts(lang: str, ver: str) -> tuple:
    """取指定语言的标题与描述（标题取首行；`{version}` 替换成真实版本号）。

    ⚠️ 标题只取**首行** —— 源文件里第一行就是标题，其余是描述。
    """
    if lang not in LANG_FILES:
        raise ValueError("未知语言 %r（可选：%s）"
                         % (lang, " / ".join(sorted(LANG_FILES))))
    tfile, dfile = LANG_FILES[lang]
    tpath = ITEM_DIR / tfile
    dpath = ITEM_DIR / dfile
    for p in (tpath, dpath):
        if not p.is_file():
            raise FileNotFoundError("缺少文案源文件：%s" % p)
    title = tpath.read_text(encoding="utf-8").strip().splitlines()[0]
    description = dpath.read_text(encoding="utf-8").strip()
    description = description.replace(VERSION_PLACEHOLDER, ver)
    return title, description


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
    """VDF 字符串处理：**一个字符都不转义**。

    ⚠️ **实测（2026-11-30）SteamCMD 的 KeyValues 解析器不处理转义**：

    * `\"` ⇒ 它把引号当成字符串结束 ⇒ 后半段被当成**键名** ⇒
      触发断言 `key name too long` 并**截断描述**（实测 1198 / 3780 字符）；
    * `\\\\` ⇒ 不被解开 ⇒ 路径里的反斜杠变成两个
      （线上显示 `%LOCALAPPDATA%\\\\.uoc2\\\\save`）。

    ⇒ 描述里一律用**中文弯引号**、路径用**单个反斜杠**，原样写入。
    """
    assert '"' not in s, ("VDF 值里不能有 ASCII 直双引号（会截断描述）"
                          "—— 改成中文弯引号 “ ”")
    return s


def write_vdf(tag: str, ver: str, content_dir: Path, preview: Path,
              title: str, description: str, changenote: str,
              publishedfileid: str = "0", visibility: str = "2") -> Path:
    """生成 Steamworks 的 item 提交文件 `workshop_item.vdf`。

    ⚠️ 格式**照兄弟 mod 已验证的那份**（同一个游戏、同一个创意工坊）：
    `appid / publishedfileid / contentfolder / previewfile / visibility /
    title / description / changenote`。
    ⚠️ **visibility 用 SteamCMD 那套枚举**（与游戏内那套不是一回事）：
    `0`=公开列出、`2`=私有、`3`=未列出；**上传是"整份配置覆盖"** ——
    VDF 里写什么，上传后就是什么。
    """
    out = OUT_ROOT / ("workshop_item_%s.vdf" % tag)
    body = [
        '"workshopitem"',
        "{",
        '    "appid" "809230"',
        '    "publishedfileid" "%s"' % publishedfileid,
        '    "contentfolder" "%s"' % _vdf_escape(str(content_dir)),
        '    "previewfile" "%s"' % _vdf_escape(str(preview)),
        '    "visibility" "%s"' % visibility,
        '    "title" "%s"' % _vdf_escape(title),
        '    "description" "%s"' % _vdf_escape(description),
        '    "changenote" "%s"' % _vdf_escape(changenote),
        "}",
        "",
    ]
    with io.open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(body))
    return out


def build(dry: bool = False, visibility: str = "private",
          preview_kind: str = "thumbnail", lang: str = DEFAULT_LANG) -> int:
    ver = version()
    tag = "v" + ver
    zpath = DIST / ("uoc2-save-modifier-%s.zip" % tag)
    out = OUT_ROOT / tag
    vis = VISIBILITY.get(visibility)
    if vis is None:
        log("[NG ] 未知可见性 %r（可选：%s）"
            % (visibility, " / ".join(VISIBILITY)))
        return 1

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

    # ---- 1. 压缩包内容自检（**在复制之前** ⇒ 坏包不会进 build/）----
    with zipfile.ZipFile(zpath) as z:
        names = set(z.namelist())
        missing = [r for r in REQUIRED if r not in names]
        if missing:
            log("[NG ] 压缩包里缺 %d 个必需文件：" % len(missing))
            for r in missing:
                log("        - %s" % r)
            return 1
        # 包里的版本号必须与仓库一致
        m = re.search(r'^__version__\s*=\s*"([^"]+)"',
                      z.read("uoc2-save-modifier/src/save_modifier_web/version.py")
                      .decode("utf-8"), re.M)
        pkg_ver = m.group(1) if m else "?"
        if pkg_ver != ver:
            log("[NG ] 包里的版本号（%s）与仓库（%s）不一致 —— 别发" % (pkg_ver, ver))
            return 1
        zip_entries = len([n for n in names if not n.endswith("/")])

    # ---- 2. contentfolder = 只有那一个压缩包 ----
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    content_zip = out / (CONTENT_ZIP_NAME % ver)
    shutil.copy2(zpath, content_zip)
    log("       上传内容：%s（%d 个文件 / %.1f MB，来自 %s）"
        % (content_zip.name, zip_entries, content_zip.stat().st_size / 1048576.0,
           zpath.name))

    # ---- 3. 清单（写在 contentfolder **外面** —— 否则它也会被上传给玩家）----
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
        "content_zip": content_zip.name,
        "content_zip_sha256": _sha256(content_zip.read_bytes()),
        "package_file_count": zip_entries,
        "uploaded_file_count": len(files),
        "uploaded_total_bytes": total,
        "files": files,
    }
    mpath = OUT_ROOT / ("manifest_%s.json" % tag)
    with io.open(mpath, "w", encoding="utf-8", newline="") as f:
        f.write(json.dumps(manifest, ensure_ascii=False, indent=1))

    log("")
    log("[OK ] 内容树就绪：%s" % out)
    log("       上传内容：%s" % content_zip.name)
    log("       清单（**不在**上传内容里）：%s" % mpath.name)

    # ---- 6. 生成 Steam 提交文件（workshop_item.vdf）----
    item_dir = ITEM_DIR
    title, description = read_texts(lang, ver)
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
    # previewfile = item 的**主预览图**（item 封面 / 列表小图）——
    # ⚠️ VDF **只有这一个图字段**；额外的预览图（Additional Preview Images）
    # 只能到 Steamworks 网页后台手动上传，SteamCMD 管不了。
    # 方形缩略封面是"封面"，1920×1080 那张留给网页后台当额外预览图。
    if preview_kind == "thumbnail":
        preview = REPO / "steam" / "art" / "thumbnail.png"
    elif preview_kind == "cover":
        preview = REPO / "steam" / "art" / "cover.png"
    else:
        log("[NG ] 未知 preview 种类 %r（可选 thumbnail / cover）" % preview_kind)
        return 1
    if not preview.is_file():
        log("[NG ] 预览图不存在：%s" % preview)
        return 1
    psize = preview.stat().st_size
    if psize >= 1024 * 1024:
        log("[NG ] 预览图 %s 有 %d 字节（≥ 1 MB）—— Steam 会拒（内容已传但整次报错）"
            % (preview.name, psize))
        return 1
    # publishedfileid：首次上传 = "0"（SteamCMD 会自动回写成新 ID）；
    # 之后 = item_id.txt 里回填的真实 ID（**绝不能是 0** —— 会造出重复物品）。
    idfile = item_dir / "item_id.txt"
    pfid = ""
    if idfile.is_file():
        for line in idfile.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pfid = line
                break
    if not pfid:
        pfid = "0"
        log("       ⚠️ 没有 item_id.txt 里的物品 ID ⇒ publishedfileid=0"
            "（= 新建物品；上传后 SteamCMD 会把新 ID 回写进 VDF）")
    vdf = write_vdf(tag, ver, out, preview, title, description, changenote, pfid,
                    visibility=vis)
    log("[OK ] Steam 提交文件：%s" % vdf.name)
    log("       previewfile = %s" % preview.name)
    log("       文案语言   = %s（**SteamCMD 只写 english 槽** ⇒ 别的语言"
        "要在 Steam 客户端/网页的编辑窗口里逐语言填）" % lang)
    log("       ⚠️ 首次上传后把 item 的 publishedfileid 回填到 steam/item/item_id.txt")

    log("")
    log("下一步（在 Steamworks 后台，见 steam/README.md）：")
    log("  1) 上传内容 = %s（里面只有那一个 zip）" % out)
    log("  2) 标题/描述/更新说明已在 %s 里生成好，直接复制" % vdf.name)
    log("  3) 主预览图（item 封面）= %s ← VDF 的 previewfile 已指定，SteamCMD 自动传"
        % preview.name)
    log("  4) **额外预览图**（1920×1080 宣传图 + 7 张界面截图）**只能手动**到")
    log("     Steamworks 网页后台上传（VDF 里没有这个字段）")
    log("  5) 上传后回填 steam/item/item_id.txt 与 docs/发布清单.md")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只看要做什么，不动手")
    ap.add_argument("--visibility", default="private", choices=sorted(VISIBILITY),
                    help="物品可见性（SteamCMD 枚举：public=0 / private=2 / unlisted=3）")
    ap.add_argument("--preview", default="thumbnail", choices=("thumbnail", "cover"),
                    help="item 的主预览图（封面）：thumbnail=方形缩略封面 / cover=1920×1080 宣传图")
    ap.add_argument("--lang", default=DEFAULT_LANG, choices=sorted(LANG_FILES),
                    help="VDF 里放哪一份文案（**只影响 SteamCMD 写的那个槽**）")
    args = ap.parse_args()
    return build(args.dry, args.visibility, args.preview, args.lang)


if __name__ == "__main__":
    sys.exit(main())
