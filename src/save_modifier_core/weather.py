# -*- coding: utf-8 -*-
"""战斗天气的读写 —— **不需要 numpy**（随包 python 没 numpy）。

存档里的天气 = `games/<场景>/weather.npz`：**一个 zip**，里面放一个
`weather.npy`（dtype `|u1`，shape = 地图的行列），**每格一个天气 id**：

| 值 | 天气 | 依据 |
|---|---|---|
| 0 | dry（正常） | `_packages/base/config/constants.yml:102` `weather_types: ["dry", "snow", "mud"]` |
| 1 | snow（雪） | 值域实测吻合（冬季战役 13 万格 snow） |
| 2 | mud（泥泞） | 值域实测吻合（诺曼底 236 格 mud） |

⚠️ **网格在部署阶段开始时生成一次**，之后不再重算
（`state/game/actions/deployment.pyc::StartDeployment.apply`
⇒ `game.weather = WeatherEngine(game.vector_map).generate(weather=game.weather_hint)`）
⇒ **直接改存档里的网格 = 改战斗中的天气**（读档时 `Game._load` 从
`weather.npz` 加载，存档时 `Game._save` 写回）。

⚠️ **`.npz` 就是 zip**：`.npy` 的头（shape/dtype）不变 ⇒ **数据段可以逐字节改**
⇒ 改完重新打包 zip 即可，**不需要 numpy**。
"""

from __future__ import annotations

import io
import re
import zipfile

__all__ = ["WEATHER_DRY", "WEATHER_SNOW", "WEATHER_MUD", "WEATHER_NAMES",
           "weather_counts", "clear_bad_weather", "read_weather_grid",
           "WeatherFormatError"]

#: 天气 id（= `weather_types` 的下标）。
WEATHER_DRY = 0
WEATHER_SNOW = 1
WEATHER_MUD = 2

#: 天气 id → 名字（英文，游戏自己的叫法）。
WEATHER_NAMES = {WEATHER_DRY: "dry", WEATHER_SNOW: "snow", WEATHER_MUD: "mud"}

#: `.npz` 里那个数组的条目名（游戏用 `load_numpy('weather.npz', attr='weather')`）。
_NPY_ENTRY = "weather.npy"


class WeatherFormatError(Exception):
    """天气数据格式不认识（不是预期的那种 `.npz`）。"""


def _npy_parts(raw: bytes):
    """拆 `.npy`：返回 `(数据起点, shape, descr)`。

    支持 numpy 的 **v1.0**（2 字节头长）与 **v2.0**（4 字节头长）。
    """
    if raw[:6] != b"\x93NUMPY":
        raise WeatherFormatError("not a .npy file")
    major = raw[6]
    if major == 1:
        head_len = int.from_bytes(raw[8:10], "little")
        start = 10 + head_len
    elif major == 2:
        head_len = int.from_bytes(raw[8:12], "little")
        start = 12 + head_len
    else:
        raise WeatherFormatError("unsupported .npy version: %r" % major)
    header = raw[10 if major == 1 else 12:start].decode("latin1")
    m = re.search(r"'descr'\s*:\s*'([^']+)'", header)
    descr = m.group(1) if m else ""
    m = re.search(r"'shape'\s*:\s*\(([^)]*)\)", header)
    shape = tuple(int(x) for x in m.group(1).split(",") if x.strip())
    return start, shape, descr


def read_weather_grid(raw: bytes):
    """读 `.npz` 里的天气网格 ⇒ `(shape, 数据段 bytes)`。

    数据段是**未压缩的** `|u1` 数组（`numpy.load` 的标准布局）。
    """
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if _NPY_ENTRY not in names:
            raise WeatherFormatError("no %s in this .npz (entries: %r)"
                                    % (_NPY_ENTRY, names))
        data = z.read(_NPY_ENTRY)
    start, shape, descr = _npy_parts(data)
    if descr not in ("|u1", "u1", "|b1", "b1"):
        raise WeatherFormatError("unknown weather grid dtype: %r" % descr)
    n = 1
    for s in shape:
        n *= s
    body = data[start:start + n]
    if len(body) != n:
        raise WeatherFormatError("weather grid length mismatch (expected %d bytes, got %d)"
                                % (n, len(body)))
    return shape, body


def weather_counts(raw: bytes) -> dict:
    """统计天气网格：返回 `{"dry": n, "snow": n, "mud": n, "total": n, "bad": n}`。"""
    shape, body = read_weather_grid(raw)
    out = {"dry": 0, "snow": 0, "mud": 0, "total": len(body), "bad": 0,
           "shape": shape}
    for b in body:
        if b == WEATHER_DRY:
            out["dry"] += 1
        elif b == WEATHER_SNOW:
            out["snow"] += 1
            out["bad"] += 1
        elif b == WEATHER_MUD:
            out["mud"] += 1
            out["bad"] += 1
        else:
            # 未知 id：也算「非正常」，一并清掉（免得留着看不懂的东西）
            out["bad"] += 1
    return out


def clear_bad_weather(raw: bytes) -> tuple:
    """把网格里**所有非 dry 的格子**改成 dry（0）。

    返回 `(新的 .npz 字节, 清掉的格子数)`。
    ⚠️ **`.npy` 的头（shape / dtype）原样保留** ⇒ 数据段逐字节改成 0；
    改完把 zip **重新打包**（条目名、顺序、日期、压缩方式都保留）。
    """
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        blobs = {i.filename: z.read(i.filename) for i in infos}

    data = blobs[_NPY_ENTRY]
    start, shape, descr = _npy_parts(data)
    if descr not in ("|u1", "u1", "|b1", "b1"):
        raise WeatherFormatError("unknown weather grid dtype: %r" % descr)
    n = 1
    for s in shape:
        n *= s
    body = data[start:start + n]
    if len(body) != n:
        raise WeatherFormatError("weather grid length mismatch (expected %d bytes, got %d)"
                                % (n, len(body)))
    cleared = sum(1 for b in body if b != WEATHER_DRY)
    if cleared:
        blobs[_NPY_ENTRY] = data[:start] + bytes(n) + data[start + n:]

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i in infos:
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type = i.compress_type
            zi.external_attr = i.external_attr
            zi.create_system = i.create_system
            zi.internal_attr = i.internal_attr
            z.writestr(zi, blobs[i.filename])
    return out.getvalue(), cleared
