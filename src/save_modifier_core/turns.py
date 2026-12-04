"""战斗回合数的**游戏侧口径** —— 难度加成与实际结算上限。

⚠️ **存档里只有 `base_num_turns`**（战斗层 `main.yml`）；
   游戏真正的结算上限是：

   ```python
   # state/game/game.pyc::Game.num_turns（@property，game.py:824）
   base_num_turns + extra_turns_on_scenario_length.get(campaign.level, 0)
   ```

   ⇒ 它是**属性**、**每次结算判定都重算**（不是建战斗那一刻定死的值）；
   难度取战役根 `main.yml` 的 `level`（读档时可得）。

   难度加成表在游戏包 `_packages/base/config/game.yml`，
   **只有 `easy` / `normal`**（`classic` / `hard` 未列 ⇒ 查表得 0）。

   ⚠️ **给目标加期限的是另一张表**（`extra_turns_on_objectives`），
   那是在 `Game.new` 建战斗时一次性写进 `objectives.yml` 的
   ⇒ 存档里的目标期限**已经含**它。
"""

from __future__ import annotations

import functools
from pathlib import Path

from . import yamlio

__all__ = ["difficulty_extra", "extra_turns_table", "num_turns",
           "GAME_CONFIG_RELPATHS", "NO_LENGTH_MODIFICATION"]

#: 难度加成表在游戏包里的**候选位置**（第一个存在的算数）。
GAME_CONFIG_RELPATHS = ("_packages/base/config/game.yml", "config/game.yml")

#: `flags` 里有这个 ⇒ 游戏**不按难度加回合**（`num_turns` 就是 `base_num_turns`）。
NO_LENGTH_MODIFICATION = "no_length_modification"


@functools.lru_cache(maxsize=8)
def extra_turns_table(game_dir: str | None) -> dict:
    """读游戏包的难度加成表 `{难度: 加几个回合}`。

    读不到游戏包 / 读不到表 ⇒ 空 dict（按 0 算，**偏保守**）。
    """
    if not game_dir:
        return {}
    base = Path(game_dir)
    for rel in GAME_CONFIG_RELPATHS:
        p = base / rel
        try:
            if not p.is_file():
                continue
            raw = p.read_bytes()
        except OSError:
            continue
        try:
            data = yamlio.load(raw)
        except Exception:
            continue
        if isinstance(data, dict):
            tab = data.get("extra_turns_on_scenario_length")
            if isinstance(tab, dict):
                return {str(k): v for k, v in tab.items()
                        if isinstance(v, int) and not isinstance(v, bool)}
    return {}


def difficulty_extra(game_dir, level, flags=None) -> int:
    """当前存档的**难度加成**（加在 `base_num_turns` 上的回合数）。

    * `flags` 含 `no_length_modification` ⇒ 游戏直接用 `base_num_turns`（加 0）；
    * 难度不在表里（如 `hard` / `classic`）⇒ 0；
    * 读不到难度 ⇒ 0。
    """
    if flags and NO_LENGTH_MODIFICATION in flags:
        return 0
    if not level:
        return 0
    tab = extra_turns_table(str(game_dir) if game_dir else None)
    return int(tab.get(str(level), 0))


def num_turns(base: int, extra: int) -> int:
    """游戏的实际结算上限（`base_num_turns` + 难度加成）。"""
    return int(base) + int(extra)
