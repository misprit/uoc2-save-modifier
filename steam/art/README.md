# Steam 创意工坊的图（封面 / 预览图）

> **这些是源资产 ⇒ 进 git**（要评审、要回滚、要跟版本走）。
> 重新生成用 `python tools\steam_shots.py`（需要**系统 Python** + Pillow）。

## 现在有什么

| 文件 | 说明 |
|---|---|
| `cover.png` | **宣传图**（左侧标题块：大中文标题 + 中文副标题 + 小英文标题；右侧界面截图；1920×1080）⇒ 走**网页后台**当额外预览图 |
| `thumbnail.png` | **item 封面（主预览图）** 512×512 —— 风格参照兄弟 mod 的 preview.png（深底 + 青绿横线 + 青绿小字 + 大标题 + 橙色条 + 版本号）；**由 VDF 的 `previewfile` 指定，SteamCMD 自动传** |
| `previews/01-overview.png` | 概览页 |
| `previews/02-units.png` | 单位页 |
| `previews/03-hqs.png` | 总部页 |
| `previews/04-cards.png` | 卡牌页 |
| `previews/05-store.png` | 商店页 |
| `previews/06-theater.png` | 战区资产页 |
| `previews/07-campaign.png` | 战役页 |

**全部是真界面截图**（隔离环境 + 存档副本，1920×1080，缩放系数 1）
⇒ 截图里看到的都是真实功能，不会和实际界面脱节。

⚠️ **每张图都必须 < 1 MB**（Steam 会拒超限的图）。`tools/steam_shots.py` 出口时会自动压：
PNG 优化 → 还超就量化到 256 色 → 还超就转 JPEG。**手工换图后自己再确认一遍大小。**

## 怎么重新生成

```bat
python tools\steam_shots.py
```

* 全程隔离：存档用**副本**、appdata 与 Edge profile 都在 `.scratch/` ⇒ **不碰玩家存档**；
* 封面文案在脚本顶部的 `COVER_TITLE` / `COVER_SUB` / `COVER_FOOT` ⇒ 改文案后重跑即可；
* 改界面后**必须重拍**（否则预览图与实际界面不一致）。

## 尺寸规格（⚠️ 待 Steamworks 后台确认）

现在统一是 **1920×1080（16:9）**。Steam 的创意工坊预览图有**最小尺寸与比例**要求，
以 Steamworks 后台的实际报错为准 ⇒ 被拒就改 `tools/steam_shots.py` 里的 `W` / `H` 重跑。

## 拍摄要注意的

* **别用真实玩家的存档** —— 脚本用的是第一个存档的**副本**；
* 界面里的中文名、贴图都来自游戏包 ⇒ **换机器拍要保证游戏本体目录能找到**
  （脚本用的是本机默认探测，Steam 上的玩家看到的是他们自己的游戏数据）；
* 宣传图左侧那块深色是留白，Steam 会按比例裁切 ⇒ 不要把关键信息放在最边缘；
* 想换 item 封面（主预览图）：`python tools\steam_build.py --preview cover|thumbnail`
  重新生成 VDF 再传，**不用进网页后台**；
* 缩略封面里的中文**必须用中文字体**（微软雅黑 / 黑体）——
  用等宽 ASCII 字体（Consolas）会渲染成方框（已踩过一次）。
