"""版本更新：检查 + 内置安装（可选）的版本、发布字段与设置决策。

本模块只 GET public latest.json，不上传本机或稿件信息，不写盘、不打印。
下载、校验与安装由 update_install 执行；检查失败静默返回 None。
版本仍以 version_info 为唯一来源，旧 latest.json（不含校验字段）继续可读。
`urlopen` 可注入，注入路径保持只传 URL 与 timeout，测试不联网。
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

from services import tls_context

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
    "expected_sha256",
    "expected_size",
    "AUTO_INSTALL_OPTION_KEY",
    "auto_install_default",
    "auto_install_enabled",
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
AUTO_INSTALL_OPTION_KEY = "update_auto_install"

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
    opener = urlopen
    try:
        if opener is None:
            opener = urllib.request.urlopen
            response_context = opener(
                LATEST_URL, timeout=timeout, context=tls_context.default_context())
        else:
            response_context = opener(LATEST_URL, timeout=timeout)
        with response_context as response:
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


def _platform_key(platform: str | None = None) -> str:
    value = sys.platform if platform is None else platform
    return {"darwin": "macos", "macos": "macos",
            "win32": "windows", "windows": "windows"}.get(value, "")


def expected_sha256(info: dict, platform: str | None = None) -> str:
    """平台包的 SHA-256；缺失或非法时返回空串，禁止自动安装。"""
    payload = info if isinstance(info, dict) else {}
    value = payload.get(f"{_platform_key(platform)}_sha256")
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{64}", value.strip()):
        return value.strip().lower()
    return ""


def expected_size(info: dict, platform: str | None = None) -> int | None:
    """平台包的正整数字节数；bool、字符串与缺失值不算有效大小。"""
    payload = info if isinstance(info, dict) else {}
    value = payload.get(f"{_platform_key(platform)}_size")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def auto_install_default() -> bool:
    """macOS 默认内置安装；Windows 须由用户主动开启。"""
    return os.name != "nt"


def auto_install_enabled(store) -> bool:
    """读内置安装选项；旧设置、空值或设置读取失败时采用平台默认。"""
    default = auto_install_default()
    try:
        value = store.get(f"options.{AUTO_INSTALL_OPTION_KEY}", default)
    except Exception:
        return default
    return default if value is None else bool(value)
