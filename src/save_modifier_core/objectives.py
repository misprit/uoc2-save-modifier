"""目标（objective）状态的判定口径 —— 界面与核心库**共用这一份**。

⚠️ 别在这里另写一套判定：界面显示的「能不能重置」与核心库真正放行的条件
必须一致（否则会出现「按钮能点、提交被拒」或反过来的错位）。

依据见 `docs/回合数修改-可行性研究.md` 第二十五节。
"""

from __future__ import annotations

__all__ = ["STATUS_NOT_DECIDED", "STATUS_FAILED", "STATUS_FAILED_FINAL",
           "STATUS_CAPTURED", "STATUS_CAPTURED_FINAL", "CAPTURE_STATES",
           "FINAL_STATES", "is_captured", "reset_check", "reset_fields",
           "RESET_REASON_CODES", "RESET_REASON_ZH", "RESET_OK_ZH"]

#: 目标状态常量（字节码实证，研究文档 §11）。
STATUS_NOT_DECIDED = 0
STATUS_FAILED = 1
STATUS_FAILED_FINAL = 2
STATUS_CAPTURED = 3
STATUS_CAPTURED_FINAL = 4

#: 「被占领」的状态集合（`captured` 属性的定义：`state >= 3`）。
CAPTURE_STATES = (STATUS_CAPTURED, STATUS_CAPTURED_FINAL)

#: 终态（游戏里不可再改状态）。
FINAL_STATES = (STATUS_FAILED_FINAL, STATUS_CAPTURED_FINAL)


def is_captured(state) -> bool:
    """目标当前是否处于「被占领」状态（= 游戏的 `captured` 属性）。"""
    return (isinstance(state, int) and not isinstance(state, bool)
            and state >= STATUS_CAPTURED)


#: 判定不通过的原因码 —— **稳定标识**，界面与 i18n 都按它取文案。
#: （不直接把中文拼进错误消息 ⇒ 英文界面不会出现混排。）
RESET_REASON_CODES = (
    "not_failed",         # 没有判失败
    "primary",            # 主要目标（丢了本来就能再抢）
    "never_captured",     # 从未被占领过
    "not_take_hold",      # 不是「占领并守住」型
    "no_hold",            # 不需要坚守（丢了还能再抢）
    "no_deadline",        # 没有期限（丢了还能再抢）
    "deadline_passed",    # 期限已过
)

#: 原因码 → 中文短语（**不含目标 id**，id 由调用方拼在前面 ⇒ 一条 i18n 模板搞定）。
RESET_REASON_ZH = {
    "not_failed": "这个目标没有判失败，不需要重置",
    "primary": "主要目标丢失后本来就能再抢，不需要重置",
    "never_captured": "这个目标从来没有被占领过，不需要重置",
    "not_take_hold": "只有「占领并守住」的目标丢了才会没救",
    "no_hold": "这个目标不需要坚守（丢了还能再抢）",
    "no_deadline": "这个目标没有期限（丢了还能再抢）",
    "deadline_passed": "期限已经过了，重置也来不及了",
}

#: 放行时的提示（改回未决后玩家要做的事）。
RESET_OK_ZH = "重置后这个目标回到从未被占领的状态，需要你重新打下来"


def reset_check(obj: dict, current_turn) -> tuple:
    """这个目标能不能「改回未决」。返回 `(可以, 原因码)`。

    原因码见 `RESET_REASON_CODES`（放行时原因码为空串 `""`）。

    规则（用户 2026-12-04 定义，研究文档 §25）：只有「要求 X 回合占领并守住」的
    目标，玩家**占领过又丢失**、且**期限未过**（当前回合 Z < X）时，才允许重置。
    """
    if not isinstance(obj, dict):
        return False, "not_failed"
    state = obj.get("state")
    model = obj.get("model")
    model = model if isinstance(model, dict) else {}

    if state != STATUS_FAILED_FINAL:
        return False, "not_failed"
    if obj.get("primary"):
        return False, "primary"
    taken = model.get("_taken")
    if not (isinstance(taken, int) and not isinstance(taken, bool) and taken > 0):
        return False, "never_captured"
    if model.get("type") != "take_hold":
        return False, "not_take_hold"
    hold = model.get("hold")
    if not (isinstance(hold, int) and not isinstance(hold, bool) and hold > 0):
        return False, "no_hold"
    turns = model.get("turns")
    if not (isinstance(turns, int) and not isinstance(turns, bool) and turns > 0):
        return False, "no_deadline"
    if (isinstance(current_turn, int) and not isinstance(current_turn, bool)
            and current_turn >= turns):
        return False, "deadline_passed"
    return True, ""


def reset_fields(obj: dict) -> None:
    """把目标**就地**改成「从未被玩家占领过」（写盘由调用方负责）。"""
    obj["state"] = STATUS_NOT_DECIDED
    obj["end_turn_state"] = STATUS_NOT_DECIDED
    obj["turn_captured"] = None
    obj["earned"] = None
    model = obj.get("model")
    if isinstance(model, dict):
        # `_taken` = 占领回合号；置 0 = 「从未被占领」
        # （schema：`Required('_taken', default=0)`）。
        model["_taken"] = 0
