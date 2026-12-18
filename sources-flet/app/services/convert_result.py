"""仅核验本次初排进程给出的路径，不扫描目录猜测文件。"""
from __future__ import annotations

import asyncio
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

from services import engine_bridge as EB


@dataclass(frozen=True)
class Result:
    title: str
    level: str
    detail: str = ""
    directory: str = ""
    tex: str = ""
    pdf: str = ""
    failed_compile: bool = False
    needs_name: bool = False
    needs_metadata: bool = False


class _Receipt:
    def __init__(self, call, enabled=True):
        call.receipt_token = secrets.token_hex(16) if enabled else ""
        self.prefix = f"SLCN-CONVERT/{call.receipt_token} "
        self.payload = {}
        self.seen = False

    def read(self, line):
        if line.startswith(self.prefix):
            try:
                value = json.loads(line[len(self.prefix):])
            except (ValueError, RecursionError):
                value = None
            self.payload = value if not self.seen and isinstance(value, dict) else {}
            self.seen = True


async def preview_naming(source, out, author, name, article_type="original"):
    """只读预估。无 AI、无表单临时文件、无产物动作，失败可退回手动预演。"""
    fallback = Result("暂时无法预估输出文件夹", "warn", "请用「预演转换」核对输出位置。")
    if any(value.startswith('-') for value in (source, out, author, name)):
        return fallback
    try:
        call = EB.convert_call(source=source, out=out, author=author, name=name,
                               article_type=article_type, dry_run=True)
        call.explicit_api_only = True
        receipt = _Receipt(call)
        code = await asyncio.wait_for(EB.run_call(call, on_stderr=receipt.read), timeout=15)
    except (OSError, RuntimeError, ValueError, asyncio.TimeoutError):
        return fallback
    data = receipt.payload
    if code == 2 and data.get('stage') == 'name':
        title = '请检查手动命名' if name or author else '未能根据第一作者自动命名'
        return Result(title, 'warn', '点「修改命名」填写命名用作者或有效的输出名称。', needs_name=True)
    if (code not in (0, 2) or data.get('stage') != 'plan'
            or not all(isinstance(data.get(k), str) and data[k] for k in ('name', 'directory'))
            or data.get('origin') != ('name' if name else 'author' if author else 'source')):
        return fallback
    origin = {'name': '手动指定', 'author': f'按手填作者 {author} 命名', 'source': '自动命名'}
    title = f"预计输出文件夹  {data['name']}  ·  {origin[data['origin']]}"
    source_author = data.get('author')
    if source_author is not None and not isinstance(source_author, str):
        return fallback
    title += '  ·  源稿第一作者 ' + (source_author or '未识别')
    detail = data['directory'] + ('\n请用「预演转换」检查目标目录。' if code else '')
    return Result(title, 'warn' if code else 'info', detail)


class Conversion(_Receipt):
    def __init__(self, call, preview=False):
        self.argv = call.option_argv
        self.ordinary = (call.entry == "convert.py" and not preview and not {
            "--dry-run", "--metadata-preview-out", "--ai-taskbook-version", "--ai-workflow",
            "--verify-refs", "--verify-plan", "--coop-taskbook-only", "--coop-replies",
        }.intersection(self.argv))
        super().__init__(call, self.ordinary)
        self.reason = ""
        self.plan = ""

    def consume(self, line):
        if self.ordinary and line.startswith("SLCN-CONVERT/"):
            self.read(line)
            return True
        if "--dry-run" in self.argv and line.startswith("输出到    "):
            self.plan = "预计生成 " + line.split(maxsplit=1)[-1].strip()
        if not self.reason and line.strip().startswith("❌"):
            self.reason = line.strip()[1:].strip()[:240]
        return False

    def arg(self, flag):
        return self.argv[self.argv.index(flag) + 1] if flag in self.argv[:-1] else ""

    def result(self, code):
        data = self.payload
        stage = data.get("stage")
        source = Path(self.arg("--source")).name
        if code == 2 and stage == "name":
            return Result("请补填或更正输出名称", "error", self.reason or "点「修改命名」填写输出名称后再试。", needs_name=True)
        fallback = (Result("转换已结束，无法核实本轮产物", "warn", "请查看运行日志确认输出位置。")
                    if code == 0 else Result(f"初排未完成（退出码 {code}）", "warn" if code == 1 else "error",
                                             self.reason or "请展开运行日志查看原因。"))
        compile_requested = "--compile" in self.argv
        failed = stage == "compile_failed" and code == 2 and compile_requested
        if not (failed or (stage == "generated" and code == 0)):
            return fallback
        if data.get("compiled") is not compile_requested or not self.arg("--out"):
            return fallback
        try:
            root = Path(self.arg("--out")).resolve(strict=True)
            directory = Path(data["directory"]).resolve(strict=True)
            tex = Path(data["tex"]).resolve(strict=True)
            same_root = directory == root and tex.stem == root.name
            if ((directory.parent != root and not same_root) or not directory.is_dir() or tex.parent != directory
                    or tex.suffix.lower() != ".tex" or not tex.is_file()):
                return fallback
            pdf = ""
            if compile_requested and not failed:
                file = Path(data["pdf"]).resolve(strict=True)
                if file != tex.with_suffix(".pdf") or not file.is_file():
                    return fallback
                pdf = str(file)
        except (KeyError, TypeError, ValueError, OSError, RuntimeError):
            return fallback
        parts = [source]
        for key, label in (("fixes", "规则命中"), ("warnings", "提示"), ("applied", "引用库回填")):
            if type(data.get(key)) is int:
                parts.append(f"{label} {data[key]} 项")
        missing = data.get("unrecognized")
        needs_metadata = isinstance(missing, list) and bool(missing) and all(isinstance(x, str) for x in missing)
        if needs_metadata:
            parts.append("未识别：" + "、".join(missing))
        if failed:
            title = "编译未通过，已保留初排 TeX"
            parts.append(self.reason or "请查看运行日志，或打开 TeX 排查。")
        elif not compile_requested:
            title = "已生成初排 TeX，本轮未选择编译 PDF"
        elif data.get("repaired") is True:
            title = "本机已自动修复编译问题，PDF 已生成"
        else:
            title = "初排完成，PDF 已生成"
        if needs_metadata:
            title = title.removeprefix("初排完成，") + f"，{len(missing)} 项信息待补填"
            parts.append("补填后请重新转换，或直接编辑生成的 TeX。")
        level = "error" if failed else "warn" if needs_metadata else "ok"
        return Result(title, level, " · ".join(filter(None, parts)),
                      str(directory), str(tex), pdf, failed, needs_metadata=needs_metadata)
