"""版本更新提示（A 方案）：检查源 + 版本比较 + 下载页决策（纯函数，无副作用）。

发版侧每次打 tag 都会把 `latest.json` 作为 Release 资产发布
（`{"version": "1.7.3", "macos": "<url>", "windows": "<url>", "notes": "..."}`）；
本模块是 GUI 的另一半：**只 GET 一个 public 文件**，不上传任何本机或稿件信息，
不写盘、不打印、不下载替换。

设计约束（用户已批准 A 方案）：
- 免签名 zip 发布形态 → 只提示 + 跳浏览器，不做自动替换（引擎契约
  `Engine/docs/ENGINE_API.md:886` 同样规定「只提示、不自动替换」）。
- 离线 / 超时 / HTTP 错 / 坏 JSON / 缺字段 → 一律静默跳过，绝不抛异常、不弹窗。
- 版本单一来源是 `Engine/slcn/__init__.py` 的 `__version__`（经 `version_info` 读），
  这里只做字符串比较，不引入第二份版本号。

`urlopen` 可注入，测试用假件覆盖全部失败路径，不联网。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

__all__ = [
    "LATEST_URL",
    "RELEASES_URL",
    "TIMEOUT",
    "OPTION_KEY",
    "RESULT_NEWER",
    "RESULT_SAME",
    "RESULT_UNAVAILABLE",
    "parse_version",
    "is_newer",
    "validated",
    "fetch_latest",
    "fetch_fixture",
    "download_url",
    "result_of",
    "decide",
    "enabled_in",
]

#: 检查源：固定 URL，便于测试替换，也是「只访问这一个地址」的硬承诺。
LATEST_URL = (
    "https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic"
    "/releases/latest/download/latest.json"
)

#: `latest.json` 缺平台字段时的回退：Release 页面本身（用户自己挑包）。
RELEASES_URL = (
    "https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/latest"
)

#: 短超时：后台检查不许拖住启动。
TIMEOUT = 5.0

#: 设置开关的键（`store.get("options.<KEY>")`）。
OPTION_KEY = "update_check"

RESULT_NEWER = "newer"
RESULT_SAME = "same"
RESULT_UNAVAILABLE = "unavailable"


def parse_version(value) -> tuple[int, ...] | None:
    """`"v1.7.3"` → `(1, 7, 3)`；预发布 / 非数字 / 空 / 单词 → None。

    保守口径：`1.7.3-beta` 这类带后缀的版本解析失败，调用方据此判「不更新」，
    免得预发布号被当成正式版推给编辑部。
    """
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, str):
        value = str(value)
    text = value.strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    if not text:
        return None
    parts = text.split(".")
    if len(parts) < 2:          # 「1」「173」都不是版本号，缺位补 0 只在比较时做
        return None
    numbers: list[int] = []
    for part in parts:
        if not part.isdigit():
            return None
        numbers.append(int(part))
    return tuple(numbers)


def is_newer(latest, current) -> bool:
    """语义版本点分比较：`latest > current` 才算新版；任一侧不可解析 → False。"""
    new, old = parse_version(latest), parse_version(current)
    if new is None or old is None:
        return False
    width = max(len(new), len(old))
    new += (0,) * (width - len(new))
    old += (0,) * (width - len(old))
    return new > old


def validated(payload) -> dict | None:
    """只收形状正确、`version` 可解析的 payload；其余（含非 dict）→ None。"""
    if not isinstance(payload, dict):
        return None
    if parse_version(payload.get("version")) is None:
        return None
    return payload


def fetch_latest(urlopen=None, timeout: float = TIMEOUT) -> dict | None:
    """GET `LATEST_URL` 并返回 payload；任何失败 → None（不抛、不打印、不写盘）。"""
    opener = urlopen or urllib.request.urlopen
    try:
        with opener(LATEST_URL, timeout=timeout) as response:
            raw = response.read()
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError,
            OSError, ValueError, TypeError):
        return None
    try:
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8")
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError, TypeError):
        return None
    return validated(payload)


def fetch_fixture(path) -> dict | None:
    """证据钩子：从本地文件读 payload（`P2_UPDATE_CHECK_JSON`），失败 → None。

    与 `fetch_latest` 同口径校验，好让假件也走真实的「比较 + 提示」路径。
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError, TypeError):
        return None
    return validated(payload)


def download_url(info) -> str:
    """按 OS 取平台包地址；缺字段 / 空值 → 回退 Release 页面。"""
    payload = info if isinstance(info, dict) else {}
    key = "windows" if os.name == "nt" else "macos"
    value = payload.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return RELEASES_URL


def result_of(info, current) -> str:
    """启动日志用的结果串：`newer` / `same` / `unavailable`（不含稿件信息）。"""
    payload = validated(info)
    if payload is None:
        return RESULT_UNAVAILABLE
    if is_newer(payload.get("version"), current):
        return RESULT_NEWER
    return RESULT_SAME


def enabled_in(store, default: bool = True) -> bool:
    """读设置开关；没有 store / 键缺失 → 默认开启（A 方案默认提示）。"""
    try:
        value = store.get(f"options.{OPTION_KEY}", default)
    except Exception:  # noqa: BLE001 替身 store 可能没有 get：按默认走
        return default
    return default if value is None else bool(value)


def decide(info, *, current=None, enabled: bool = True) -> dict | None:
    """该不该提示：开关关 / 取数失败 / 当前版本未知 / 不比当前新 → None，否则原样返回。"""
    if not enabled:
        return None
    payload = validated(info)
    if payload is None:
        return None
    if not is_newer(payload.get("version"), current):
        return None
    return payload
